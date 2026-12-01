"""Models for the simulated equipment, trained on simulator output.

IMPORTANT: these models are trained AND evaluated on data produced by
app.telemetry.simulator. Their metrics describe how well they recover the simulator's own
degradation process on held-out simulated runs. They say nothing about real machines and
are labelled "simulator" everywhere they are shown.
"""

from __future__ import annotations

import json
import random

import joblib
import mlflow
import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.ensemble import IsolationForest
from sklearn.metrics import roc_auc_score

from app.ml.features import regression_metrics
from app.ml.train import SEED, TrainedModel, _binary_metrics, _track
from app.telemetry.features import ANOMALY_FEATURES, FEATURE_NAMES, SHORT_WINDOW, RollingFeatures, residuals
from app.telemetry.profiles import SIMULATED_MINUTES_PER_READING, EquipmentType
from app.telemetry.scoring import ARTIFACT_DIR
from app.telemetry.simulator import FAULTS, MachineSim, Simulator

RUL_CAP_HOURS = 24.0
FAILURE_HORIZON_HOURS = 6.0
N_RUNS = 420
DATASET = "simulator-v1"
SIM_TYPES = [t.value for t in EquipmentType if t is not EquipmentType.TURBOFAN]
OTHER_FAULTS = [key for key in FAULTS if key != "bearing_wear"]


def generate_runs(n_runs: int = N_RUNS, seed: int = SEED) -> pd.DataFrame:
    """Simulate independent single-machine runs: healthy operation, sudden faults, and
    bearing wear run to failure. Labels come from the simulator's ground truth."""
    rng = random.Random(seed)
    rows: list[dict] = []
    for run in range(n_runs):
        machine = MachineSim(f"R{run}", rng.choice(SIM_TYPES), rng.choice(["running", "running", "running", "idle"]))
        sim = Simulator([machine], seed=rng.randrange(1 << 30))
        rolling = RollingFeatures()
        scenario = rng.choices(["wear", "fault", "healthy"], weights=[55, 30, 15])[0]
        warmup = rng.randint(40, 150)
        fault_key = "bearing_wear" if scenario == "wear" else rng.choice(OTHER_FAULTS) if scenario == "fault" else None
        limit = warmup + (900 if scenario == "wear" else 70 if scenario == "fault" else 120)

        for step in range(1, limit + 1):
            if step == warmup + 1 and fault_key:
                sim.inject_fault(machine.code, fault_key, rng.uniform(0.3, 1.0))
            reading = sim.step()[0]
            if reading.stopped:  # failed: the run is over
                break
            data = reading.as_dict()
            features = rolling.update(residuals(machine.equipment_type, data), data["load_pct"])
            if step < SHORT_WINDOW:
                continue
            strength = machine.fault.strength / machine.fault.severity if machine.fault else 0.0
            # Anomaly ground truth: clearly abnormal, clearly healthy, or left out as ambiguous.
            if (machine.fault and machine.fault.key != "bearing_wear" and strength >= 1.0) or machine.wear >= 0.5:
                anomaly = 1
            elif machine.fault is None and machine.wear < 0.05:
                anomaly = 0
            else:
                anomaly = -1
            true_rul = machine.true_rul_hours or 0.0
            rows.append({
                "run": run, "step": step, "scenario": scenario, **features,
                "rul_true": true_rul, "rul": min(true_rul, RUL_CAP_HOURS),
                "fails_soon": int(true_rul <= FAILURE_HORIZON_HOURS), "anomaly": anomaly,
            })
    return pd.DataFrame(rows)


def train_sim_models() -> list[TrainedModel]:
    frame = generate_runs()
    runs = np.random.default_rng(SEED).permutation(frame["run"].unique())
    n_test, n_val = int(len(runs) * 0.15), int(len(runs) * 0.15)
    test_runs, val_runs = set(runs[:n_test]), set(runs[n_test : n_test + n_val])
    test = frame[frame["run"].isin(test_runs)]
    val = frame[frame["run"].isin(val_runs)]
    train = frame[~frame["run"].isin(test_runs | val_runs)]
    version = f"seed{SEED}-runs{N_RUNS}"
    split = f"{frame['run'].nunique()} simulated runs split by run: {train['run'].nunique()} train, {val['run'].nunique()} validation, {test['run'].nunique()} test."
    caveat = " Trained and evaluated on simulator output only; not evidence about real equipment."
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    results: list[TrainedModel] = []

    # ---- remaining useful life
    params = dict(n_estimators=700, learning_rate=0.04, max_depth=5, subsample=0.8, colsample_bytree=0.8, min_child_weight=5)
    rul_model = xgb.XGBRegressor(**params, objective="reg:squarederror", random_state=SEED, early_stopping_rounds=50, n_jobs=4)
    rul_model.fit(train[FEATURE_NAMES], train["rul"], eval_set=[(val[FEATURE_NAMES], val["rul"])], verbose=False)
    predict = lambda x: np.clip(rul_model.predict(x[FEATURE_NAMES]), 0, RUL_CAP_HOURS)  # noqa: E731
    test_pred = predict(test)
    degrading = (test["rul_true"] <= RUL_CAP_HOURS).to_numpy()
    sample = test.assign(predicted=test_pred).sample(n=min(300, len(test)), random_state=SEED)
    results.append(_track(
        TrainedModel(
            name="sim-rul-xgboost", task="rul", algorithm="XGBoost regressor", dataset=DATASET, dataset_version=version,
            metrics={
                "test": regression_metrics(test["rul"], test_pred),
                "test_degrading": regression_metrics(test.loc[degrading, "rul"], test_pred[degrading]),
                "validation": regression_metrics(val["rul"], predict(val)),
            },
            params={**params, "best_iteration": int(rul_model.best_iteration), "features": len(FEATURE_NAMES),
                    "rul_cap_hours": RUL_CAP_HOURS, "unit": "simulated hours"},
            protocol=f"{split} Target: simulator ground-truth remaining life in simulated hours, capped at {RUL_CAP_HOURS:.0f}. "
                     f"'test_degrading' covers only rows with less than {RUL_CAP_HOURS:.0f} h left." + caveat,
            evaluation={"test_points": [
                {"unit": int(r.run), "actual": round(float(r.rul), 2), "predicted": round(float(r.predicted), 2)}
                for r in sample.itertuples()
            ], "axis_max": RUL_CAP_HOURS, "axis_unit": "simulated hours"},
        ),
        "simulated-equipment", mlflow.xgboost, rul_model,
    ))
    rul_model.save_model(ARTIFACT_DIR / "rul_xgboost.json")

    # ---- fails within the horizon
    params = dict(n_estimators=500, learning_rate=0.05, max_depth=4, subsample=0.8, colsample_bytree=0.8)
    positives = int(train["fails_soon"].sum())
    failure_model = xgb.XGBClassifier(
        **params, objective="binary:logistic", eval_metric="logloss", random_state=SEED, early_stopping_rounds=40,
        n_jobs=4, scale_pos_weight=float((len(train) - positives) / max(1, positives)),
    )
    failure_model.fit(train[FEATURE_NAMES], train["fails_soon"], eval_set=[(val[FEATURE_NAMES], val["fails_soon"])], verbose=False)
    results.append(_track(
        TrainedModel(
            name="sim-failure-xgboost", task="failure_classification", algorithm="XGBoost classifier", dataset=DATASET,
            dataset_version=version,
            metrics={
                "test": _binary_metrics(test["fails_soon"].to_numpy(), failure_model.predict_proba(test[FEATURE_NAMES])[:, 1]),
                "validation": _binary_metrics(val["fails_soon"].to_numpy(), failure_model.predict_proba(val[FEATURE_NAMES])[:, 1]),
            },
            params={**params, "horizon_hours": FAILURE_HORIZON_HOURS, "threshold": 0.5, "best_iteration": int(failure_model.best_iteration)},
            protocol=f"{split} Target: machine fails within {FAILURE_HORIZON_HOURS:.0f} simulated hours. Metrics are per reading on test runs." + caveat,
        ),
        "simulated-equipment", mlflow.xgboost, failure_model,
    ))
    failure_model.save_model(ARTIFACT_DIR / "failure_xgboost.json")

    # ---- anomaly detection (unsupervised; labels only for evaluation)
    healthy = train.loc[train["anomaly"] == 0, ANOMALY_FEATURES].to_numpy(dtype=np.float32)
    forest_params = dict(n_estimators=300, max_samples=512, contamination="auto")
    forest = IsolationForest(**forest_params, random_state=SEED, n_jobs=4).fit(healthy)
    threshold = float(np.quantile(-forest.score_samples(healthy), 0.995))
    labelled = test[test["anomaly"] >= 0]
    scores = -forest.score_samples(labelled[ANOMALY_FEATURES].to_numpy(dtype=np.float32))
    y = labelled["anomaly"].to_numpy()
    results.append(_track(
        TrainedModel(
            name="sim-anomaly-iforest", task="anomaly", algorithm="Isolation Forest", dataset=DATASET, dataset_version=version,
            metrics={"validation": {
                "auroc": round(float(roc_auc_score(y, scores)), 4),
                "recall_near_failure": round(float((scores[y == 1] >= threshold).mean()), 3),
                "false_alarm_rate_healthy": round(float((scores[y == 0] >= threshold).mean()), 3),
                "n": int(len(y)),
            }},
            params={**forest_params, "threshold": round(threshold, 5), "healthy_rows": int(len(healthy))},
            protocol=f"{split} Fitted without labels on healthy training readings. Evaluated on test runs: healthy readings vs "
                     "readings with a fully developed injected fault or wear above 50%; ambiguous readings are excluded. "
                     "Alert threshold: 99.5th percentile of healthy training scores." + caveat,
        ),
        "simulated-equipment", mlflow.sklearn, forest, skops_trusted_types=["sklearn.tree._tree.Tree"],
    ))
    joblib.dump(forest, ARTIFACT_DIR / "anomaly_iforest.joblib")

    (ARTIFACT_DIR / "meta.json").write_text(json.dumps({
        "features": FEATURE_NAMES, "rul_cap_hours": RUL_CAP_HOURS, "failure_horizon_hours": FAILURE_HORIZON_HOURS,
        "anomaly_threshold": threshold, "minutes_per_reading": SIMULATED_MINUTES_PER_READING, "dataset_version": version,
    }, indent=2))
    return results
