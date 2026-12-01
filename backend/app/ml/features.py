"""C-MAPSS feature engineering shared by training and inference.

Leakage controls:
- train/validation split is by engine unit, never by row;
- the scaler and the informative-sensor list are fitted on training units only;
- rolling features look backwards only.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

RUL_CAP = 125  # piecewise-linear target: degradation is not observable early in life
SEQUENCE_LENGTH = 30
ROLL_SHORT, ROLL_LONG = 10, 30
FAILURE_HORIZON = 30  # "fails within N cycles" classification target
SENSORS = [f"s{i}" for i in range(1, 22)]


@dataclass
class Preprocessor:
    """Fitted on training units: which sensors carry signal, and how to scale them."""

    sensors: list[str]
    mean: dict[str, float]
    std: dict[str, float]

    @classmethod
    def fit(cls, train: pd.DataFrame) -> Preprocessor:
        spread = train[SENSORS].std()
        sensors = [s for s in SENSORS if spread[s] > 1e-3]  # drop flat sensors
        return cls(
            sensors=sensors,
            mean={s: float(train[s].mean()) for s in sensors},
            std={s: float(train[s].std()) for s in sensors},
        )

    def scale(self, frame: pd.DataFrame) -> pd.DataFrame:
        scaled = frame[["unit", "cycle"]].copy()
        for s in self.sensors:
            scaled[s] = (frame[s] - self.mean[s]) / self.std[s]
        return scaled

    def to_dict(self) -> dict:
        return {"sensors": self.sensors, "mean": self.mean, "std": self.std}

    @classmethod
    def from_dict(cls, data: dict) -> Preprocessor:
        return cls(**data)


def add_rul(train: pd.DataFrame) -> pd.DataFrame:
    """Training units run to failure, so RUL = last cycle - current cycle."""
    out = train.copy()
    out["rul_true"] = out.groupby("unit")["cycle"].transform("max") - out["cycle"]
    out["rul"] = out["rul_true"].clip(upper=RUL_CAP)
    return out


def split_units(units: np.ndarray, validation_fraction: float = 0.2, seed: int = 42) -> tuple[set[int], set[int]]:
    rng = np.random.default_rng(seed)
    shuffled = rng.permutation(np.sort(units))
    cut = int(round(len(shuffled) * validation_fraction))
    return set(shuffled[cut:].tolist()), set(shuffled[:cut].tolist())


def tabular_features(scaled: pd.DataFrame, sensors: list[str]) -> pd.DataFrame:
    """Per-cycle features for tree models: level, smoothed level, volatility and trend."""
    grouped = scaled.groupby("unit", sort=False)
    columns: dict[str, pd.Series] = {"cycle": scaled["cycle"].astype(float)}
    for s in sensors:
        series = grouped[s]
        short = series.transform(lambda x: x.rolling(ROLL_SHORT, min_periods=1).mean())
        long = series.transform(lambda x: x.rolling(ROLL_LONG, min_periods=1).mean())
        columns[s] = scaled[s]
        columns[f"{s}_mean{ROLL_SHORT}"] = short
        columns[f"{s}_mean{ROLL_LONG}"] = long
        columns[f"{s}_std{ROLL_LONG}"] = series.transform(lambda x: x.rolling(ROLL_LONG, min_periods=2).std()).fillna(0.0)
        columns[f"{s}_trend"] = short - long  # recent level relative to the longer window
    return pd.DataFrame(columns, index=scaled.index)


def sequences(scaled: pd.DataFrame, sensors: list[str], last_only: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """Sliding windows of SEQUENCE_LENGTH cycles. Returns (windows, row_index) where
    row_index is the dataframe index of each window's final cycle. Units shorter than the
    window are left-padded with their first row."""
    windows, index = [], []
    for _, unit in scaled.groupby("unit", sort=False):
        values = unit[sensors].to_numpy(dtype=np.float32)
        if len(values) < SEQUENCE_LENGTH:
            pad = np.repeat(values[:1], SEQUENCE_LENGTH - len(values), axis=0)
            values = np.vstack([pad, values])
            rows = unit.index[-1:]
            starts = [0]
        else:
            starts = range(len(values) - SEQUENCE_LENGTH + 1)
            rows = unit.index[SEQUENCE_LENGTH - 1 :]
        if last_only:
            starts, rows = [list(starts)[-1]], rows[-1:]
        for start, row in zip(starts, rows, strict=True):
            windows.append(values[start : start + SEQUENCE_LENGTH])
            index.append(row)
    return np.stack(windows), np.asarray(index)


def feature_label(name: str) -> str:
    """Human-readable name for a tabular feature, e.g. 's11_mean30'."""
    from app.ml.datasets import CMAPSS_SENSOR_NAMES

    if name == "cycle":
        return "Operating cycles"
    sensor, _, suffix = name.partition("_")
    base = CMAPSS_SENSOR_NAMES.get(sensor, sensor)
    labels = {
        "": "",
        f"mean{ROLL_SHORT}": f" ({ROLL_SHORT}-cycle mean)",
        f"mean{ROLL_LONG}": f" ({ROLL_LONG}-cycle mean)",
        f"std{ROLL_LONG}": f" ({ROLL_LONG}-cycle volatility)",
        "trend": " (recent trend)",
    }
    return base + labels.get(suffix, f" ({suffix})")


# ---------- metrics ----------

def nasa_score(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """PHM08 asymmetric score: late predictions (overestimating RUL) cost more."""
    d = np.asarray(y_pred, dtype=float) - np.asarray(y_true, dtype=float)
    return float(np.sum(np.where(d < 0, np.exp(-d / 13.0) - 1.0, np.exp(d / 10.0) - 1.0)))


def regression_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, float]:
    y_true, y_pred = np.asarray(y_true, dtype=float), np.asarray(y_pred, dtype=float)
    return {
        "rmse": round(float(np.sqrt(np.mean((y_pred - y_true) ** 2))), 3),
        "mae": round(float(np.mean(np.abs(y_pred - y_true))), 3),
        "nasa_score": round(nasa_score(y_true, y_pred), 1),
        "n": int(len(y_true)),
    }
