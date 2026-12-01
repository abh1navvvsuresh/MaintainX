"""Feature-engineering and metric tests (synthetic data, no downloads) plus the
intelligence API read paths."""

from datetime import timedelta

import pytest
from sqlalchemy import delete, select

from app.database.session import utcnow
from app.models import Anomaly, Machine, ModelVersion, Prediction
from app.services.ml import risk_level
from tests.conftest import login

API = "/api/v1"

np = pytest.importorskip("numpy", reason="install requirements-ml.txt to run ML tests")
pd = pytest.importorskip("pandas", reason="install requirements-ml.txt to run ML tests")

from app.ml.features import (  # noqa: E402
    RUL_CAP,
    SENSORS,
    SEQUENCE_LENGTH,
    Preprocessor,
    add_rul,
    nasa_score,
    regression_metrics,
    sequences,
    split_units,
    tabular_features,
)


def _fleet(units: dict[int, int], seed: int = 0) -> "pd.DataFrame":
    """Synthetic run-to-failure data: s2 drifts with age, s1 is flat, the rest is noise."""
    rng = np.random.default_rng(seed)
    frames = []
    for unit, length in units.items():
        frame = pd.DataFrame({"unit": unit, "cycle": np.arange(1, length + 1)})
        for s in SENSORS:
            frame[s] = rng.normal(0, 1, length)
        frame["s1"] = 518.67
        frame["s2"] = frame["cycle"] * 0.05 + rng.normal(0, 0.1, length)
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


# ---------- metrics ----------

def test_nasa_score_penalises_late_predictions_more():
    truth = np.array([50.0])
    early, late = nasa_score(truth, truth - 10), nasa_score(truth, truth + 10)
    assert nasa_score(truth, truth) == 0
    assert late > early > 0
    assert late == pytest.approx(np.exp(1) - 1)
    assert early == pytest.approx(np.exp(10 / 13) - 1)


def test_regression_metrics_are_computed_from_predictions():
    metrics = regression_metrics(np.array([10.0, 20.0, 30.0]), np.array([13.0, 20.0, 26.0]))
    assert metrics["mae"] == pytest.approx(7 / 3, abs=1e-3)
    assert metrics["rmse"] == pytest.approx(np.sqrt(25 / 3), abs=1e-3)
    assert metrics["n"] == 3


# ---------- features ----------

def test_rul_labels_count_down_to_zero_and_are_capped():
    labelled = add_rul(_fleet({1: 200, 2: 60}))
    unit1 = labelled[labelled.unit == 1]
    assert unit1["rul_true"].iloc[0] == 199 and unit1["rul_true"].iloc[-1] == 0
    assert unit1["rul"].max() == RUL_CAP
    assert (labelled[labelled.unit == 2]["rul"] == labelled[labelled.unit == 2]["rul_true"]).all()


def test_unit_split_is_disjoint_complete_and_reproducible():
    units = np.arange(1, 101)
    train, val = split_units(units, validation_fraction=0.2, seed=42)
    assert not train & val
    assert train | val == set(units.tolist())
    assert len(val) == 20
    assert split_units(units, seed=42) == (train, val)


def test_preprocessor_drops_flat_sensors_and_uses_only_its_fit_data():
    train = _fleet({1: 100, 2: 100})
    pre = Preprocessor.fit(train)
    assert "s1" not in pre.sensors and "s2" in pre.sensors
    shifted = _fleet({9: 100}, seed=1)
    shifted["s2"] += 1000
    assert pre.scale(shifted)["s2"].mean() > 100  # held-out data never moves the scaler
    assert Preprocessor.from_dict(pre.to_dict()).mean == pre.mean


def test_tabular_features_only_look_backwards():
    frame = _fleet({1: 80, 2: 80})
    pre = Preprocessor.fit(frame)
    before = tabular_features(pre.scale(frame), pre.sensors)
    tampered = frame.copy()
    tampered.loc[(tampered.unit == 1) & (tampered.cycle > 40), pre.sensors] = 99.0
    after = tabular_features(pre.scale(tampered), pre.sensors)
    past = ((frame.unit == 1) & (frame.cycle <= 40)).to_numpy()
    pd.testing.assert_frame_equal(before[past], after[past])  # future changes cannot leak back
    other_unit = (frame.unit == 2).to_numpy()
    pd.testing.assert_frame_equal(before[other_unit], after[other_unit])  # nor across engines
    assert not before.isna().any().any()


def test_sequences_window_per_unit_and_pad_short_units():
    frame = _fleet({1: 50, 2: 12})
    pre = Preprocessor.fit(frame)
    scaled = pre.scale(frame).reset_index(drop=True)
    windows, index = sequences(scaled, pre.sensors)
    assert windows.shape == (50 - SEQUENCE_LENGTH + 1 + 1, SEQUENCE_LENGTH, len(pre.sensors))
    short = windows[-1]
    assert np.allclose(short[: SEQUENCE_LENGTH - 12], short[0])  # left-padded with the first row
    assert scaled.loc[index[-1], "unit"] == 2 and scaled.loc[index[-1], "cycle"] == 12
    last_windows, last_index = sequences(scaled, pre.sensors, last_only=True)
    assert len(last_windows) == 2
    assert list(scaled.loc[last_index, "cycle"]) == [50, 12]


# ---------- intelligence API ----------

def test_risk_bands():
    assert [risk_level(p) for p in (0.95, 0.7, 0.5, 0.2, 0.01, None)] == ["critical", "critical", "high", "medium", "low", None]


@pytest.fixture()
def scored_fleet(db):
    """Two machines with model outputs, written the way the pipeline writes them."""
    model = ModelVersion(
        name="rul-xgboost", version="test-1", task="rul", algorithm="XGBoost regressor", dataset="cmapss-fd001",
        stage="production", trained_at=utcnow(),
        metrics={"test": {"rmse": 1.0}, "protocol": "p", "params": {}, "dataset_version": "abc",
                 "evaluation": {"global_shap": {"method": "m", "rows": 5, "features": [{"feature": "s11", "label": "HPC", "mean_abs_shap": 3.2}]}}},
    )
    db.add(model)
    db.flush()
    machines = {m.code: m for m in db.scalars(select(Machine).where(Machine.code.in_(("T-601", "T-602"))))}
    now = utcnow()
    explanation = {"method": "m", "base_value": 80.0, "unit": "cycles", "contributions": [{"feature": "s11", "label": "HPC", "shap": -30.5, "value": 2.1}], "other_features_shap": -4.0, "benchmark": {"dataset_unit": 7, "true_rul_cycles": 12}}
    db.add_all([
        Prediction(machine_id=machines["T-601"].id, model_version_id=model.id, ts=now - timedelta(hours=1), rul_hours=40, failure_probability=0.3, health_score=32),
        Prediction(machine_id=machines["T-601"].id, model_version_id=model.id, ts=now, rul_hours=15, failure_probability=0.92, health_score=12, shap_values=explanation),
        Prediction(machine_id=machines["T-602"].id, model_version_id=model.id, ts=now, rul_hours=110, failure_probability=0.02, health_score=88),
        Anomaly(machine_id=machines["T-601"].id, model_version_id=model.id, ts=now, score=0.71, sensor="s11", description="HPC outlet static pressure is +3.1 standard deviations"),
    ])
    db.commit()
    yield
    for table in (Anomaly, Prediction):
        db.execute(delete(table))
    db.execute(delete(ModelVersion))
    db.commit()


def test_intelligence_endpoints_are_empty_without_models(client):
    headers = login(client, "engineer@meridian.example")
    assert client.get(f"{API}/ml/models", headers=headers).json() == []
    assert client.get(f"{API}/ml/risk", headers=headers).json() == []
    assert client.get(f"{API}/ml/explanations/global", headers=headers).json() is None
    overview = client.get(f"{API}/ml/overview", headers=headers).json()
    assert overview["machines_scored"] == 0 and overview["models_registered"] == 0
    assert client.get(f"{API}/ml/risk").status_code == 401


def test_risk_ranking_uses_latest_prediction_per_machine(client, scored_fleet):
    headers = login(client, "engineer@meridian.example")
    ranking = client.get(f"{API}/ml/risk", headers=headers).json()
    assert [(r["machine_code"], r["risk_level"], r["rul_hours"]) for r in ranking] == [("T-601", "critical", 15), ("T-602", "low", 110)]

    overview = client.get(f"{API}/ml/overview", headers=headers).json()
    assert overview["machines_scored"] == 2
    assert {c["key"]: c["count"] for c in overview["risk_counts"]} == {"critical": 1, "high": 0, "medium": 0, "low": 1}
    assert overview["anomalies_24h"] == 1
    assert overview["unscored_reason"]


def test_predictions_flow_into_dashboard_machines_and_filters(client, scored_fleet):
    headers = login(client, "engineer@meridian.example")
    predictions = client.get(f"{API}/dashboard/summary", headers=headers).json()["predictions"]
    assert predictions == {"models_available": True, "average_health_score": 50.0, "machines_scored": 2, "predicted_failures_24h": 1}

    machine = client.get(f"{API}/machines/T-601", headers=headers).json()
    assert machine["prediction"]["rul_hours"] == 15 and machine["prediction"]["model_name"] == "rul-xgboost"

    critical = client.get(f"{API}/machines", params={"risk": "critical"}, headers=headers).json()
    assert [m["code"] for m in critical["items"]] == ["T-601"]
    assert client.get(f"{API}/machines", params={"risk": "high"}, headers=headers).json()["total"] == 0
    assert client.get(f"{API}/machines", params={"risk": "bogus"}, headers=headers).status_code == 422


def test_machine_prediction_history_explanation_and_anomalies(client, scored_fleet):
    headers = login(client, "engineer@meridian.example")
    history = client.get(f"{API}/ml/machines/T-601/predictions", headers=headers).json()
    assert [p["rul_hours"] for p in history["points"]] == [40, 15]
    assert history["explanation"]["contributions"][0]["shap"] == -30.5
    assert history["explanation"]["benchmark"]["true_rul_cycles"] == 12
    assert client.get(f"{API}/ml/machines/T-602/predictions", headers=headers).json()["explanation"] is None
    assert client.get(f"{API}/ml/machines/NOPE/predictions", headers=headers).status_code == 404

    anomalies = client.get(f"{API}/ml/anomalies", params={"machine": "T-601"}, headers=headers).json()
    assert len(anomalies) == 1 and anomalies[0]["sensor"] == "s11"
    assert client.get(f"{API}/ml/anomalies", params={"machine": "T-602"}, headers=headers).json() == []

    assert client.get(f"{API}/ml/explanations/global", headers=headers).json()["features"][0]["feature"] == "s11"
    assert [e["machine_code"] for e in client.get(f"{API}/ml/explanations", headers=headers).json()] == ["T-601"]
    trend = client.get(f"{API}/ml/risk-trend", params={"hours": 24}, headers=headers).json()
    assert sum(p["machines_scored"] for p in trend["points"]) == 3
