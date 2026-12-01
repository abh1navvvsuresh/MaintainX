"""Phase 2 pipeline: train, register, then replay benchmark engines and score them.

    python -m app.ml.pipeline train    # download data, train all models, register them
    python -m app.ml.pipeline score    # replay C-MAPSS test engines onto the turbofan
                                       # machines and write predictions / anomalies
    python -m app.ml.pipeline sim      # models for the simulated equipment, trained on
                                       # simulator run-to-failure data (used live)
    python -m app.ml.pipeline all

Which machines get predictions, and why only those: the RUL models are trained on
C-MAPSS turbofan data, so they are only valid on telemetry from that distribution. The six
turbofan machines therefore replay real C-MAPSS *test* engines (source
"dataset:cmapss-fd001") and are scored. The other machines carry simulated telemetry that
these models were never trained on, so they stay unscored rather than getting a number
that would mean nothing.
"""

from __future__ import annotations

import argparse
import json
from datetime import timedelta

import joblib
import numpy as np
import pandas as pd
import xgboost as xgb
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.database.session import SessionLocal, utcnow
from app.ml import datasets, train
from app.ml.features import RUL_CAP, Preprocessor, feature_label, tabular_features
from app.models import Anomaly, Machine, ModelVersion, Prediction, SensorReading
from app.telemetry.profiles import EquipmentType

SUBSET = "FD001"
REPLAY_SOURCE = f"dataset:cmapss-{SUBSET.lower()}"
# Models whose outputs are written to the fleet. The rest are benchmark comparisons.
SERVING = {"rul-xgboost", "failure-xgboost", "anomaly-iforest", "sim-rul-xgboost", "sim-failure-xgboost", "sim-anomaly-iforest"}
TOP_CONTRIBUTIONS = 8


def tree_shap(model, x: pd.DataFrame) -> tuple[np.ndarray, float, str]:  # type: ignore[no-untyped-def]
    """Exact TreeSHAP values. Uses the shap library; falls back to XGBoost's built-in
    TreeSHAP (the same algorithm) if the installed shap cannot parse this XGBoost model."""
    try:
        import shap

        explainer = shap.TreeExplainer(model)
        values = np.asarray(explainer.shap_values(x))
        return values, float(np.ravel(explainer.expected_value)[0]), "shap.TreeExplainer"
    except Exception as error:  # noqa: BLE001 - version incompatibilities surface as varied errors
        print(f"  shap.TreeExplainer unavailable ({type(error).__name__}); using XGBoost TreeSHAP")
        contribs = model.get_booster().predict(xgb.DMatrix(x), pred_contribs=True)
        return contribs[:, :-1], float(contribs[0, -1]), "xgboost.pred_contribs"


# ---------- train + register ----------

def run_training() -> list[train.TrainedModel]:
    for spec in datasets.SPECS.values():
        datasets.ensure_downloaded(spec)
    data = train.prepare_cmapss(SUBSET)
    results: list[train.TrainedModel] = []

    print("Training rul-xgboost ...")
    xgb_result, xgb_model = train.train_rul_xgboost(data)
    sample = data.x_val.sample(n=min(2000, len(data.x_val)), random_state=train.SEED)
    values, _, method = tree_shap(xgb_model, sample)
    importance = np.abs(values).mean(axis=0)
    order = np.argsort(importance)[::-1][:15]
    xgb_result.evaluation["global_shap"] = {
        "method": method,
        "rows": int(len(sample)),
        "features": [
            {"feature": sample.columns[i], "label": feature_label(sample.columns[i]), "mean_abs_shap": round(float(importance[i]), 4)}
            for i in order
        ],
    }
    results.append(xgb_result)

    for label, trainer in (("rul-lstm", train.train_rul_lstm), ("rul-tcn", train.train_rul_tcn)):
        print(f"Training {label} ...")
        results.append(trainer(data))
    print("Training failure-xgboost ...")
    results.append(train.train_failure_classifier(data)[0])
    print("Training anomaly detectors ...")
    results.extend(train.train_anomaly_models(data))
    print("Training fault-xgboost ...")
    results.append(train.train_fault_classifier())

    with SessionLocal() as db:
        register(db, results)
        db.commit()
    for r in results:
        headline = r.metrics.get("test") or r.metrics.get("validation")
        print(f"  {r.name:<22} {json.dumps(headline)}")
    return results


def register(db: Session, results: list[train.TrainedModel]) -> None:
    now = utcnow()
    for r in results:
        db.execute(update(ModelVersion).where(ModelVersion.name == r.name).values(stage="archived"))
        version = f"{now:%Y.%m.%d}-{(r.mlflow_run_id or 'local')[:6]}"
        db.add(ModelVersion(
            name=r.name, version=version, task=r.task, algorithm=r.algorithm, dataset=r.dataset,
            mlflow_run_id=r.mlflow_run_id, trained_at=now,
            stage="production" if r.name in SERVING else "benchmark",
            metrics={
                **r.metrics, "protocol": r.protocol, "params": r.params,
                "dataset_version": r.dataset_version, "evaluation": r.evaluation,
            },
        ))


def run_sim_training() -> list[train.TrainedModel]:
    """Models for the simulated equipment, trained on simulator output (see sim_models)."""
    from app.ml import sim_models

    print("Training models for simulated equipment ...")
    results = sim_models.train_sim_models()
    with SessionLocal() as db:
        register(db, results)
        db.commit()
    for r in results:
        print(f"  {r.name:<22} {json.dumps(r.metrics.get('test') or r.metrics.get('validation'))}")
    return results


# ---------- replay + score ----------

def _current(db: Session, name: str) -> ModelVersion:
    model = db.scalar(
        select(ModelVersion).where(ModelVersion.name == name, ModelVersion.stage == "production")
        .order_by(ModelVersion.trained_at.desc())
    )
    if model is None:
        raise SystemExit(f"No production version of '{name}'. Run: python -m app.ml.pipeline train")
    return model


def run_scoring() -> None:
    artifacts = train.artifact_path(SUBSET.lower())
    pre_data = json.loads((artifacts / "preprocessor.json").read_text())
    feature_names = pre_data.pop("features")
    pre = Preprocessor.from_dict(pre_data)
    rul_model = xgb.XGBRegressor()
    rul_model.load_model(artifacts / "rul_xgboost.json")
    failure_model = xgb.XGBClassifier()
    failure_model.load_model(artifacts / "failure_xgboost.json")
    forest = joblib.load(artifacts / "anomaly_iforest.joblib")
    threshold = json.loads((artifacts / "anomaly_thresholds.json").read_text())["iforest"]

    _, raw_test, test_rul = datasets.load_cmapss(SUBSET)

    with SessionLocal() as db:
        rul_version, anomaly_version = _current(db, "rul-xgboost"), _current(db, "anomaly-iforest")
        machines = db.scalars(
            select(Machine).where(Machine.equipment_type == EquipmentType.TURBOFAN.value).order_by(Machine.code)
        ).all()
        if not machines:
            raise SystemExit("No turbofan machines found. Run: python -m app.seed")

        # Spread the replayed engines across the degradation range: most critical first.
        ranked = test_rul.sort_values().index.to_numpy()
        positions = np.linspace(0, len(ranked) - 1, len(machines)).round().astype(int)
        end = utcnow().replace(minute=0, second=0, microsecond=0)

        for machine, unit in zip(machines, ranked[positions], strict=True):
            raw = raw_test[raw_test["unit"] == unit].reset_index(drop=True)
            scaled = pre.scale(raw).reset_index(drop=True)
            x = tabular_features(scaled, pre.sensors)[feature_names]
            rul = np.clip(rul_model.predict(x), 0, RUL_CAP)
            failure = failure_model.predict_proba(x)[:, 1]
            scores = -forest.score_samples(scaled[pre.sensors].to_numpy(dtype=np.float32))
            # One flight cycle is replayed as one hour, so RUL in cycles reads as hours.
            stamps = [end - timedelta(hours=len(raw) - 1 - i) for i in range(len(raw))]

            for table in (SensorReading, Prediction, Anomaly):
                db.execute(delete(table).where(table.machine_id == machine.id))

            db.add_all(
                SensorReading(
                    machine_id=machine.id, ts=ts, source=REPLAY_SOURCE,
                    temperature_c=round((row.s4 - 491.67) * 5 / 9, 2),  # LPT outlet, deg R -> deg C
                    pressure_bar=round(row.s7 * 0.0689476, 3),  # HPC outlet, psia -> bar
                    speed_rpm=round(float(row.s9), 1),  # physical core speed
                    vibration_mm_s=None, load_pct=None,  # not measured in C-MAPSS
                    features={"cycle": int(row.cycle), **{s: float(getattr(row, s)) for s in pre.sensors}},
                )
                for ts, row in zip(stamps, raw.itertuples(index=False), strict=True)
            )

            values, base, method = tree_shap(rul_model, x.iloc[[-1]])
            contributions = sorted(zip(feature_names, values[0], x.iloc[-1], strict=True), key=lambda c: -abs(c[1]))
            explanation = {
                "method": method,
                "base_value": round(base, 2),
                "unit": "cycles of remaining life",
                "contributions": [
                    {"feature": f, "label": feature_label(f), "shap": round(float(s), 3), "value": round(float(v), 3)}
                    for f, s, v in contributions[:TOP_CONTRIBUTIONS]
                ],
                "other_features_shap": round(float(sum(s for _, s, _ in contributions[TOP_CONTRIBUTIONS:])), 3),
                "benchmark": {"dataset_unit": int(unit), "true_rul_cycles": int(test_rul.loc[unit])},
            }
            db.add_all(
                Prediction(
                    machine_id=machine.id, model_version_id=rul_version.id, ts=ts,
                    rul_hours=round(float(r), 1), failure_probability=round(float(p), 4),
                    health_score=round(float(r) / RUL_CAP * 100, 1),
                    shap_values=explanation if i == len(raw) - 1 else None,
                )
                for i, (ts, r, p) in enumerate(zip(stamps, rul, failure, strict=True))
            )

            z = scaled[pre.sensors].to_numpy()
            flagged = np.flatnonzero(scores >= threshold)
            for i in flagged:
                sensor = pre.sensors[int(np.argmax(np.abs(z[i])))]
                db.add(Anomaly(
                    machine_id=machine.id, model_version_id=anomaly_version.id, ts=stamps[i], score=round(float(scores[i]), 4),
                    sensor=sensor,
                    description=f"{datasets.CMAPSS_SENSOR_NAMES[sensor]} is {z[i].max() if abs(z[i].max()) > abs(z[i].min()) else z[i].min():+.1f} standard deviations from the healthy baseline",
                ))
            print(f"  {machine.code}: C-MAPSS test unit {unit}, {len(raw)} cycles, predicted RUL {rul[-1]:.0f} "
                  f"(true {int(test_rul.loc[unit])}), failure risk {failure[-1]:.0%}, {len(flagged)} anomalies")
        db.commit()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=["train", "score", "sim", "all"])
    step = parser.parse_args().step
    if step in ("train", "all"):
        run_training()
    if step in ("score", "all"):
        run_scoring()
    if step in ("sim", "all"):
        run_sim_training()


if __name__ == "__main__":
    main()
