"""Streaming features and rule-based detection for simulated equipment.

Readings are turned into load-compensated residuals: how many noise standard deviations
each sensor sits from its healthy expected value at the current load. Residuals make one
set of rules and one set of models work across every equipment type.

Plain Python on purpose: the API process uses this without numpy.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from statistics import fmean, pstdev

from app.telemetry.profiles import PROFILES, SENSOR_KEYS, EquipmentType, expected_value

SHORT_WINDOW, LONG_WINDOW = 6, 36  # readings: one and six simulated hours

SENSOR_LABELS = {
    "temperature_c": "Temperature",
    "vibration_mm_s": "Vibration",
    "pressure_bar": "Pressure",
    "speed_rpm": "Speed",
}
FEATURE_NAMES: list[str] = [
    f"{sensor}_{stat}" for sensor in SENSOR_KEYS for stat in ("now", "mean_short", "mean_long", "std_long", "trend")
] + ["load_pct"]
ANOMALY_FEATURES: list[str] = [f"{sensor}_mean_short" for sensor in SENSOR_KEYS]

_STAT_LABELS = {
    "now": "",
    "mean_short": " (1 h mean)",
    "mean_long": " (6 h mean)",
    "std_long": " (6 h volatility)",
    "trend": " (recent trend)",
}


def feature_label(name: str) -> str:
    if name == "load_pct":
        return "Load"
    for sensor in SENSOR_KEYS:
        if name.startswith(sensor + "_"):
            return SENSOR_LABELS[sensor] + _STAT_LABELS.get(name[len(sensor) + 1 :], "")
    return name


def residuals(equipment_type: str, reading: dict) -> dict[str, float]:
    """Sensor deviations from the healthy expected value, in noise standard deviations."""
    profile = PROFILES[EquipmentType(equipment_type)]
    return {
        sensor: (reading[sensor] - expected_value(profile, sensor, reading["load_pct"])) / getattr(profile, sensor).noise
        for sensor in SENSOR_KEYS
    }


class RollingFeatures:
    """Per-machine rolling window of residuals -> the model feature vector."""

    def __init__(self) -> None:
        self.window: deque[dict[str, float]] = deque(maxlen=LONG_WINDOW)

    def update(self, z: dict[str, float], load_pct: float) -> dict[str, float]:
        self.window.append(z)
        features: dict[str, float] = {}
        for sensor in SENSOR_KEYS:
            series = [row[sensor] for row in self.window]
            short = fmean(series[-SHORT_WINDOW:])
            long = fmean(series)
            features[f"{sensor}_now"] = z[sensor]
            features[f"{sensor}_mean_short"] = short
            features[f"{sensor}_mean_long"] = long
            features[f"{sensor}_std_long"] = pstdev(series) if len(series) > 1 else 0.0
            features[f"{sensor}_trend"] = short - long
        features["load_pct"] = load_pct
        return features

    def reset(self) -> None:
        self.window.clear()


# ---------- threshold rules ----------

RULE_SIGMA = 5.0  # a sensor must sit this far from expected ...
RULE_CONSECUTIVE = 3  # ... for this many readings in a row
RULE_CATEGORIES = {
    "temperature_c": "temperature_threshold",
    "vibration_mm_s": "excessive_vibration",
    "pressure_bar": "pressure_abnormality",
    "speed_rpm": "speed_abnormality",
}


@dataclass(frozen=True)
class RuleHit:
    sensor: str
    category: str
    sigma: float  # signed deviation at the moment the rule fired
    severity: str

    @property
    def description(self) -> str:
        direction = "above" if self.sigma > 0 else "below"
        return f"{SENSOR_LABELS[self.sensor]} is {abs(self.sigma):.1f} standard deviations {direction} the expected value at this load"


def severity_for_sigma(sigma: float) -> str:
    magnitude = abs(sigma)
    return "critical" if magnitude >= 15 else "high" if magnitude >= 9 else "medium"


class ThresholdRules:
    """Fires when a residual stays beyond RULE_SIGMA for RULE_CONSECUTIVE readings.
    Deterministic and dependency-free, so basic protection never relies on a model."""

    def __init__(self) -> None:
        self.streak = dict.fromkeys(SENSOR_KEYS, 0)

    def update(self, z: dict[str, float]) -> list[RuleHit]:
        hits = []
        for sensor in SENSOR_KEYS:
            self.streak[sensor] = self.streak[sensor] + 1 if abs(z[sensor]) >= RULE_SIGMA else 0
            if self.streak[sensor] >= RULE_CONSECUTIVE:
                hits.append(RuleHit(sensor, RULE_CATEGORIES[sensor], z[sensor], severity_for_sigma(z[sensor])))
        return hits

    def reset(self) -> None:
        self.streak = dict.fromkeys(SENSOR_KEYS, 0)
