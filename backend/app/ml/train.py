"""Train and evaluate every Phase 2 model.

All reported "test" metrics are measured on held-out data the model never saw:
- C-MAPSS: the official test split, last cycle of each test engine against RUL_FDxxx.txt,
  with the standard piecewise-linear RUL cap applied to labels.
- AI4I: a stratified 20% hold-out.
Nothing in this module invents a number; every metric is computed from predictions.
"""

from __future__ import annotations

import inspect
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import joblib
import mlflow
import numpy as np
import pandas as pd
import torch
import xgboost as xgb
from sklearn.ensemble import IsolationForest
from sklearn.metrics import (
    confusion_matrix,
    f1_score,
    precision_recall_fscore_support,
    roc_auc_score,
)
from sklearn.model_selection import train_test_split
from torch import nn

from app.core.config import BACKEND_DIR
from app.ml import datasets
from app.ml.features import (
    FAILURE_HORIZON,
    RUL_CAP,
    SEQUENCE_LENGTH,
    Preprocessor,
    add_rul,
    regression_metrics,
    sequences,
    split_units,
    tabular_features,
)

ARTIFACT_DIR = BACKEND_DIR / "artifacts"
MLFLOW_URI = f"sqlite:///{(BACKEND_DIR / 'mlflow.db').as_posix()}"
MLFLOW_ARTIFACTS = (BACKEND_DIR / "mlartifacts").as_uri()
SEED = 42


@dataclass
class TrainedModel:
    """What the registry needs to know about one trained model."""

    name: str
    task: str  # rul | failure_classification | anomaly | fault_classification
    algorithm: str
    dataset: str
    dataset_version: str
    metrics: dict
    params: dict
    protocol: str
    evaluation: dict = field(default_factory=dict)  # chart data for the UI
    mlflow_run_id: str | None = None
    version: str = ""


def _seed_everything() -> None:
    np.random.seed(SEED)
    torch.manual_seed(SEED)
    torch.use_deterministic_algorithms(True, warn_only=True)


def _setup_mlflow(experiment: str) -> None:
    mlflow.set_tracking_uri(MLFLOW_URI)
    if mlflow.get_experiment_by_name(experiment) is None:
        mlflow.create_experiment(experiment, artifact_location=MLFLOW_ARTIFACTS)
    mlflow.set_experiment(experiment)


def _log_model(flavor, model, name: str, **kwargs) -> None:  # type: ignore[no-untyped-def]
    """Log and register a model. The artifact argument is `name` in MLflow 3 and
    `artifact_path` in MLflow 2."""
    key = "name" if "name" in inspect.signature(flavor.log_model).parameters else "artifact_path"
    flavor.log_model(model, **{key: "model"}, registered_model_name=name, **kwargs)


def _flat(metrics: dict, prefix: str = "") -> dict[str, float]:
    out: dict[str, float] = {}
    for key, value in metrics.items():
        if isinstance(value, dict):
            out.update(_flat(value, f"{prefix}{key}_"))
        elif isinstance(value, (int, float)):
            out[f"{prefix}{key}"] = float(value)
    return out


def _track(result: TrainedModel, experiment: str, flavor=None, model=None, **log_kwargs) -> TrainedModel:  # type: ignore[no-untyped-def]
    _setup_mlflow(experiment)
    with mlflow.start_run(run_name=result.name) as run:
        mlflow.log_params({**result.params, "dataset": result.dataset, "dataset_version": result.dataset_version, "seed": SEED})
        mlflow.log_metrics(_flat(result.metrics))
        mlflow.set_tag("protocol", result.protocol)
        mlflow.log_dict(result.evaluation, "evaluation.json")
        if flavor is not None:
            _log_model(flavor, model, result.name, **log_kwargs)
        result.mlflow_run_id = run.info.run_id
    return result


# ====================================================================================
# C-MAPSS
# ====================================================================================

@dataclass
class CmapssData:
    subset: str
    pre: Preprocessor
    train: pd.DataFrame  # scaled, with rul / rul_true, training units only
    val: pd.DataFrame
    test: pd.DataFrame  # scaled
    test_rul: pd.Series  # true RUL at each test unit's last cycle (uncapped)
    x_train: pd.DataFrame
    x_val: pd.DataFrame
    x_test_last: pd.DataFrame  # one row per test unit: its final cycle
    y_test: np.ndarray  # capped true RUL, aligned with x_test_last


def prepare_cmapss(subset: str = "FD001") -> CmapssData:
    raw_train, raw_test, test_rul = datasets.load_cmapss(subset)
    labelled = add_rul(raw_train)
    train_units, val_units = split_units(labelled["unit"].unique(), seed=SEED)
    fit_frame = labelled[labelled["unit"].isin(train_units)]
    pre = Preprocessor.fit(fit_frame)  # fitted on training units only

    def scaled(frame: pd.DataFrame) -> pd.DataFrame:
        out = pre.scale(frame)
        for column in ("rul", "rul_true"):
            if column in frame:
                out[column] = frame[column].to_numpy()
        return out.reset_index(drop=True)

    train = scaled(fit_frame)
    val = scaled(labelled[labelled["unit"].isin(val_units)])
    test = scaled(raw_test)
    x_test = tabular_features(test, pre.sensors)
    last_rows = test.groupby("unit")["cycle"].idxmax()
    return CmapssData(
        subset=subset, pre=pre, train=train, val=val, test=test, test_rul=test_rul,
        x_train=tabular_features(train, pre.sensors),
        x_val=tabular_features(val, pre.sensors),
        x_test_last=x_test.loc[last_rows.to_numpy()],
        y_test=test_rul.loc[last_rows.index].clip(upper=RUL_CAP).to_numpy(dtype=float),
    )


def _rul_protocol(subset: str) -> str:
    return (
        f"C-MAPSS {subset}. Trained on 80% of training engines, early-stopped on the other 20% "
        f"(split by engine). Test metrics use the official test split: prediction at each test "
        f"engine's last cycle vs RUL_{subset}.txt, labels capped at {RUL_CAP} cycles."
    )


def _rul_evaluation(data: CmapssData, test_pred: np.ndarray, extra: dict | None = None) -> dict:
    units = data.test.groupby("unit")["cycle"].idxmax().index.to_numpy()
    return {
        "test_points": [
            {"unit": int(u), "actual": float(a), "predicted": round(float(p), 2)}
            for u, a, p in zip(units, data.y_test, test_pred, strict=True)
        ],
        **(extra or {}),
    }


def train_rul_xgboost(data: CmapssData) -> tuple[TrainedModel, xgb.XGBRegressor]:
    params = dict(n_estimators=800, learning_rate=0.03, max_depth=5, subsample=0.8, colsample_bytree=0.7, min_child_weight=5, reg_lambda=1.0)
    model = xgb.XGBRegressor(**params, objective="reg:squarederror", random_state=SEED, early_stopping_rounds=50, n_jobs=4)
    model.fit(data.x_train, data.train["rul"], eval_set=[(data.x_val, data.val["rul"])], verbose=False)
    clip = lambda p: np.clip(p, 0, RUL_CAP)  # noqa: E731
    test_pred = clip(model.predict(data.x_test_last))
    result = TrainedModel(
        name="rul-xgboost", task="rul", algorithm="XGBoost regressor", dataset=f"cmapss-{data.subset.lower()}",
        dataset_version=datasets.dataset_version("cmapss"),
        metrics={
            "test": regression_metrics(data.y_test, test_pred),
            "validation": regression_metrics(data.val["rul"], clip(model.predict(data.x_val))),
        },
        params={**params, "best_iteration": int(model.best_iteration), "features": data.x_train.shape[1]},
        protocol=_rul_protocol(data.subset),
        evaluation=_rul_evaluation(data, test_pred),
    )
    out = ARTIFACT_DIR / data.subset.lower()
    out.mkdir(parents=True, exist_ok=True)
    model.save_model(out / "rul_xgboost.json")
    (out / "preprocessor.json").write_text(json.dumps({**data.pre.to_dict(), "features": list(data.x_train.columns)}))
    return _track(result, "rul", mlflow.xgboost, model), model


class LSTMRegressor(nn.Module):
    def __init__(self, n_features: int, hidden: int = 64, layers: int = 2, dropout: float = 0.2) -> None:
        super().__init__()
        self.lstm = nn.LSTM(n_features, hidden, num_layers=layers, batch_first=True, dropout=dropout)
        self.head = nn.Sequential(nn.Linear(hidden, 32), nn.ReLU(), nn.Dropout(dropout), nn.Linear(32, 1))

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        output, _ = self.lstm(x)
        return self.head(output[:, -1]).squeeze(-1)


class TemporalBlock(nn.Module):
    """Dilated causal convolution block with a residual connection."""

    def __init__(self, c_in: int, c_out: int, kernel: int, dilation: int, dropout: float) -> None:
        super().__init__()
        self.pad = (kernel - 1) * dilation
        self.conv1 = nn.Conv1d(c_in, c_out, kernel, padding=self.pad, dilation=dilation)
        self.conv2 = nn.Conv1d(c_out, c_out, kernel, padding=self.pad, dilation=dilation)
        self.drop = nn.Dropout(dropout)
        self.skip = nn.Conv1d(c_in, c_out, 1) if c_in != c_out else nn.Identity()

    def _causal(self, conv: nn.Conv1d, x: torch.Tensor) -> torch.Tensor:
        return conv(x)[..., : -self.pad]  # trim the right side so no future leaks in

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        y = self.drop(torch.relu(self._causal(self.conv1, x)))
        y = self.drop(torch.relu(self._causal(self.conv2, y)))
        return torch.relu(y + self.skip(x))


class TCNRegressor(nn.Module):
    def __init__(self, n_features: int, channels: int = 32, kernel: int = 3, dropout: float = 0.2) -> None:
        super().__init__()
        blocks, c_in = [], n_features
        for dilation in (1, 2, 4, 8):
            blocks.append(TemporalBlock(c_in, channels, kernel, dilation, dropout))
            c_in = channels
        self.tcn = nn.Sequential(*blocks)
        self.head = nn.Linear(channels, 1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.head(self.tcn(x.transpose(1, 2))[..., -1]).squeeze(-1)


def _train_sequence_model(name: str, algorithm: str, model: nn.Module, data: CmapssData, params: dict) -> TrainedModel:
    _seed_everything()
    sensors = data.pre.sensors
    x_train, idx_train = sequences(data.train, sensors)
    x_val, idx_val = sequences(data.val, sensors)
    x_test, _ = sequences(data.test, sensors, last_only=True)
    y_train = data.train.loc[idx_train, "rul"].to_numpy(dtype=np.float32)
    y_val = data.val.loc[idx_val, "rul"].to_numpy(dtype=np.float32)

    xt, yt = torch.from_numpy(x_train), torch.from_numpy(y_train / RUL_CAP)
    xv = torch.from_numpy(x_val)
    optimiser = torch.optim.Adam(model.parameters(), lr=params["lr"], weight_decay=1e-5)
    loss_fn = nn.MSELoss()
    generator = torch.Generator().manual_seed(SEED)

    def predict(x: torch.Tensor) -> np.ndarray:
        model.eval()
        with torch.no_grad():
            parts = [model(x[i : i + 2048]) for i in range(0, len(x), 2048)]
        return np.clip(torch.cat(parts).numpy() * RUL_CAP, 0, RUL_CAP)

    best_rmse, best_state, patience, history = float("inf"), None, 0, []
    started = time.perf_counter()
    for epoch in range(params["max_epochs"]):
        model.train()
        order = torch.randperm(len(xt), generator=generator)
        for start in range(0, len(order), params["batch_size"]):
            batch = order[start : start + params["batch_size"]]
            optimiser.zero_grad()
            loss_fn(model(xt[batch]), yt[batch]).backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimiser.step()
        val_rmse = float(np.sqrt(np.mean((predict(xv) - y_val) ** 2)))
        history.append({"epoch": epoch + 1, "val_rmse": round(val_rmse, 3)})
        if val_rmse < best_rmse - 1e-3:
            best_rmse, patience = val_rmse, 0
            best_state = {k: v.clone() for k, v in model.state_dict().items()}
        else:
            patience += 1
            if patience >= params["patience"]:
                break
    assert best_state is not None
    model.load_state_dict(best_state)
    test_pred = predict(torch.from_numpy(x_test))

    result = TrainedModel(
        name=name, task="rul", algorithm=algorithm, dataset=f"cmapss-{data.subset.lower()}",
        dataset_version=datasets.dataset_version("cmapss"),
        metrics={
            "test": regression_metrics(data.y_test, test_pred),
            "validation": regression_metrics(y_val, predict(xv)),
        },
        params={**params, "epochs_run": len(history), "sequence_length": SEQUENCE_LENGTH, "features": len(sensors),
                "train_seconds": round(time.perf_counter() - started, 1)},
        protocol=_rul_protocol(data.subset),
        evaluation=_rul_evaluation(data, test_pred, {"training_curve": history}),
    )
    out = ARTIFACT_DIR / data.subset.lower()
    out.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), out / f"{name.replace('-', '_')}.pt")
    return _track(result, "rul", mlflow.pytorch, model, input_example=x_test[:2])


def train_rul_lstm(data: CmapssData) -> TrainedModel:
    _seed_everything()
    params = dict(hidden=64, layers=2, dropout=0.2, lr=1e-3, batch_size=256, max_epochs=60, patience=8)
    model = LSTMRegressor(len(data.pre.sensors), params["hidden"], params["layers"], params["dropout"])
    return _train_sequence_model("rul-lstm", "LSTM (2 layers, 64 units)", model, data, params)


def train_rul_tcn(data: CmapssData) -> TrainedModel:
    _seed_everything()
    params = dict(channels=32, kernel=3, dropout=0.2, lr=2e-3, batch_size=256, max_epochs=60, patience=8)
    model = TCNRegressor(len(data.pre.sensors), params["channels"], params["kernel"], params["dropout"])
    return _train_sequence_model("rul-tcn", "Temporal CNN (4 dilated causal blocks)", model, data, params)


def _binary_metrics(y_true: np.ndarray, proba: np.ndarray, threshold: float = 0.5) -> dict:
    predicted = proba >= threshold
    precision, recall, f1, _ = precision_recall_fscore_support(y_true, predicted, average="binary", zero_division=0)
    return {
        "auroc": round(float(roc_auc_score(y_true, proba)), 4),
        "precision": round(float(precision), 3),
        "recall": round(float(recall), 3),
        "f1": round(float(f1), 3),
        "positives": int(np.sum(y_true)),
        "n": int(len(y_true)),
    }


def train_failure_classifier(data: CmapssData) -> tuple[TrainedModel, xgb.XGBClassifier]:
    """Probability that an engine fails within FAILURE_HORIZON cycles."""
    y_train = (data.train["rul_true"] <= FAILURE_HORIZON).astype(int)
    y_val = (data.val["rul_true"] <= FAILURE_HORIZON).astype(int)
    y_test = (data.test_rul.to_numpy() <= FAILURE_HORIZON).astype(int)
    params = dict(n_estimators=600, learning_rate=0.05, max_depth=4, subsample=0.8, colsample_bytree=0.7)
    model = xgb.XGBClassifier(
        **params, objective="binary:logistic", eval_metric="logloss", random_state=SEED,
        early_stopping_rounds=40, n_jobs=4, scale_pos_weight=float((y_train == 0).sum() / max(1, (y_train == 1).sum())),
    )
    model.fit(data.x_train, y_train, eval_set=[(data.x_val, y_val)], verbose=False)
    test_proba = model.predict_proba(data.x_test_last)[:, 1]
    result = TrainedModel(
        name="failure-xgboost", task="failure_classification", algorithm="XGBoost classifier",
        dataset=f"cmapss-{data.subset.lower()}", dataset_version=datasets.dataset_version("cmapss"),
        metrics={
            "test": _binary_metrics(y_test, test_proba),
            "validation": _binary_metrics(y_val.to_numpy(), model.predict_proba(data.x_val)[:, 1]),
        },
        params={**params, "horizon_cycles": FAILURE_HORIZON, "threshold": 0.5, "best_iteration": int(model.best_iteration)},
        protocol=(
            f"C-MAPSS {data.subset}. Target: engine fails within {FAILURE_HORIZON} cycles. Test metrics use each "
            f"official test engine's last cycle, labelled from RUL_{data.subset}.txt."
        ),
    )
    out = ARTIFACT_DIR / data.subset.lower()
    model.save_model(out / "failure_xgboost.json")
    return _track(result, "failure-classification", mlflow.xgboost, model), model


class Autoencoder(nn.Module):
    def __init__(self, n_features: int) -> None:
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(n_features, 8), nn.ReLU(), nn.Linear(8, 3), nn.ReLU(), nn.Linear(3, 8), nn.ReLU(), nn.Linear(8, n_features)
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.net(x)


def train_anomaly_models(data: CmapssData) -> list[TrainedModel]:
    """Unsupervised detectors fitted only on healthy early-life cycles (true RUL above the
    cap). Evaluated on validation engines: can the score separate healthy cycles from
    cycles within FAILURE_HORIZON of failure? Labels are used for evaluation only."""
    _seed_everything()
    sensors = data.pre.sensors
    healthy = data.train.loc[data.train["rul_true"] > RUL_CAP, sensors].to_numpy(dtype=np.float32)
    val_healthy = data.val["rul_true"] > RUL_CAP
    val_failing = data.val["rul_true"] <= FAILURE_HORIZON
    eval_rows = data.val[val_healthy | val_failing]
    x_eval = eval_rows[sensors].to_numpy(dtype=np.float32)
    y_eval = (eval_rows["rul_true"] <= FAILURE_HORIZON).astype(int).to_numpy()
    protocol = (
        f"C-MAPSS {data.subset}. Fitted without labels on training-engine cycles with more than {RUL_CAP} cycles of "
        f"life left. Validation engines: healthy cycles (RUL > {RUL_CAP}) vs cycles within {FAILURE_HORIZON} of "
        "failure. The alert threshold is the 99th percentile of healthy training scores."
    )
    out = ARTIFACT_DIR / data.subset.lower()
    results = []

    def summarise(scores_train: np.ndarray, scores_eval: np.ndarray) -> tuple[dict, float]:
        threshold = float(np.quantile(scores_train, 0.99))
        flagged = scores_eval >= threshold
        return {
            "validation": {
                "auroc": round(float(roc_auc_score(y_eval, scores_eval)), 4),
                "recall_near_failure": round(float(flagged[y_eval == 1].mean()), 3),
                "false_alarm_rate_healthy": round(float(flagged[y_eval == 0].mean()), 3),
                "n": int(len(y_eval)),
            }
        }, threshold

    forest_params = dict(n_estimators=300, max_samples=512, contamination="auto")
    forest = IsolationForest(**forest_params, random_state=SEED, n_jobs=4).fit(healthy)
    metrics, forest_threshold = summarise(-forest.score_samples(healthy), -forest.score_samples(x_eval))
    joblib.dump(forest, out / "anomaly_iforest.joblib")
    results.append(_track(
        TrainedModel(
            name="anomaly-iforest", task="anomaly", algorithm="Isolation Forest", dataset=f"cmapss-{data.subset.lower()}",
            dataset_version=datasets.dataset_version("cmapss"), metrics=metrics,
            params={**forest_params, "threshold": round(forest_threshold, 5), "healthy_rows": int(len(healthy))}, protocol=protocol,
        ),
        # The forest was fitted in this process, so its tree storage type is trusted.
        "anomaly-detection", mlflow.sklearn, forest, skops_trusted_types=["sklearn.tree._tree.Tree"],
    ))

    ae_params = dict(lr=2e-3, epochs=60, batch_size=128, bottleneck=3)
    autoencoder = Autoencoder(len(sensors))
    optimiser = torch.optim.Adam(autoencoder.parameters(), lr=ae_params["lr"])
    x_healthy = torch.from_numpy(healthy)
    generator = torch.Generator().manual_seed(SEED)
    for _ in range(ae_params["epochs"]):
        order = torch.randperm(len(x_healthy), generator=generator)
        for start in range(0, len(order), ae_params["batch_size"]):
            batch = x_healthy[order[start : start + ae_params["batch_size"]]]
            optimiser.zero_grad()
            nn.functional.mse_loss(autoencoder(batch), batch).backward()
            optimiser.step()
    autoencoder.eval()

    def reconstruction_error(x: np.ndarray) -> np.ndarray:
        with torch.no_grad():
            t = torch.from_numpy(x)
            return ((autoencoder(t) - t) ** 2).mean(dim=1).numpy()

    metrics, ae_threshold = summarise(reconstruction_error(healthy), reconstruction_error(x_eval))
    torch.save(autoencoder.state_dict(), out / "anomaly_autoencoder.pt")
    results.append(_track(
        TrainedModel(
            name="anomaly-autoencoder", task="anomaly", algorithm="Dense autoencoder", dataset=f"cmapss-{data.subset.lower()}",
            dataset_version=datasets.dataset_version("cmapss"), metrics=metrics,
            params={**ae_params, "threshold": round(ae_threshold, 5), "healthy_rows": int(len(healthy))}, protocol=protocol,
        ),
        "anomaly-detection", mlflow.pytorch, autoencoder, input_example=healthy[:2],
    ))
    (out / "anomaly_thresholds.json").write_text(json.dumps({"iforest": forest_threshold, "autoencoder": ae_threshold}))
    return results


# ====================================================================================
# AI4I 2020: component failure category
# ====================================================================================

FAULT_CLASSES = ["none", "tool_wear", "heat_dissipation", "power", "overstrain"]


def ai4i_features(frame: pd.DataFrame) -> pd.DataFrame:
    x = pd.DataFrame({
        "quality": frame["quality"].map({"L": 0, "M": 1, "H": 2}).astype(float),
        "air_temp_k": frame["air_temp_k"],
        "process_temp_k": frame["process_temp_k"],
        "speed_rpm": frame["speed_rpm"],
        "torque_nm": frame["torque_nm"],
        "tool_wear_min": frame["tool_wear_min"],
    })
    x["temp_delta_k"] = x["process_temp_k"] - x["air_temp_k"]
    x["power_w"] = x["torque_nm"] * x["speed_rpm"] * 2 * np.pi / 60
    x["wear_x_torque"] = x["tool_wear_min"] * x["torque_nm"]
    return x


def train_fault_classifier() -> TrainedModel:
    frame = datasets.load_ai4i()
    # One label per row: the first flagged failure mode. Random failures (RNF) are
    # unpredictable by design, so RNF-only rows are labelled "none".
    label = pd.Series(0, index=frame.index)
    for position, column in enumerate(datasets.AI4I_FAILURE_COLUMNS, start=1):
        label = label.mask((label == 0) & (frame[column] == 1), position)
    x = ai4i_features(frame)
    x_train, x_test, y_train, y_test = train_test_split(x, label, test_size=0.2, stratify=label, random_state=SEED)
    x_fit, x_val, y_fit, y_val = train_test_split(x_train, y_train, test_size=0.2, stratify=y_train, random_state=SEED)

    counts = np.bincount(y_fit, minlength=len(FAULT_CLASSES))
    weights = (len(y_fit) / (len(FAULT_CLASSES) * np.maximum(counts, 1)))[y_fit.to_numpy()]
    params = dict(n_estimators=500, learning_rate=0.05, max_depth=4, subsample=0.9, colsample_bytree=0.9)
    model = xgb.XGBClassifier(
        **params, objective="multi:softprob", num_class=len(FAULT_CLASSES), eval_metric="mlogloss",
        random_state=SEED, early_stopping_rounds=40, n_jobs=4,
    )
    model.fit(x_fit, y_fit, sample_weight=weights, eval_set=[(x_val, y_val)], verbose=False)
    predicted = model.predict(x_test)
    precision, recall, f1, support = precision_recall_fscore_support(
        y_test, predicted, labels=range(len(FAULT_CLASSES)), zero_division=0
    )
    result = TrainedModel(
        name="fault-xgboost", task="fault_classification", algorithm="XGBoost classifier (5 classes)",
        dataset="ai4i-2020", dataset_version=datasets.dataset_version("ai4i"),
        metrics={"test": {
            "macro_f1": round(float(f1_score(y_test, predicted, average="macro")), 3),
            "accuracy": round(float((predicted == y_test).mean()), 4),
            "n": int(len(y_test)),
        }},
        params={**params, "class_weighting": "balanced", "best_iteration": int(model.best_iteration)},
        protocol=(
            "AI4I 2020. Stratified 80/20 split; the 20% hold-out is used only for the reported test metrics. "
            "Random-failure-only rows are labelled as no failure."
        ),
        evaluation={
            "classes": FAULT_CLASSES,
            "per_class": [
                {"label": FAULT_CLASSES[i], "precision": round(float(precision[i]), 3), "recall": round(float(recall[i]), 3),
                 "f1": round(float(f1[i]), 3), "support": int(support[i])}
                for i in range(len(FAULT_CLASSES))
            ],
            "confusion_matrix": confusion_matrix(y_test, predicted, labels=range(len(FAULT_CLASSES))).tolist(),
        },
    )
    out = ARTIFACT_DIR / "ai4i"
    out.mkdir(parents=True, exist_ok=True)
    model.save_model(out / "fault_xgboost.json")
    return _track(result, "fault-classification", mlflow.xgboost, model)


def artifact_path(*parts: str) -> Path:
    return ARTIFACT_DIR.joinpath(*parts)
