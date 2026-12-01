"""Optional online model scoring for simulated equipment.

The models are trained by `python -m app.ml.pipeline sim` on simulator output. If the ML
libraries or the artifacts are missing, `OnlineScorer.available` is False and the runtime
falls back to threshold rules only; nothing is estimated or made up in their place.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from app.core.config import BACKEND_DIR
from app.telemetry.features import ANOMALY_FEATURES, FEATURE_NAMES, feature_label

logger = logging.getLogger("maintainx.telemetry.scoring")
ARTIFACT_DIR = BACKEND_DIR / "artifacts" / "simulated"
TOP_CONTRIBUTIONS = 6


@dataclass(frozen=True)
class Score:
    rul_hours: float
    failure_probability: float
    anomaly_score: float
    is_anomaly: bool


class OnlineScorer:
    def __init__(self) -> None:
        self.available = False
        self.reason = "not loaded"
        self.meta: dict = {}
        try:
            import joblib
            import numpy as np
            import xgboost as xgb

            self._np, self._xgb = np, xgb
            self.meta = json.loads((ARTIFACT_DIR / "meta.json").read_text())
            if self.meta["features"] != FEATURE_NAMES:
                raise ValueError("artifact feature list does not match the running code; retrain")
            self._rul = xgb.Booster(model_file=str(ARTIFACT_DIR / "rul_xgboost.json"))
            self._failure = xgb.Booster(model_file=str(ARTIFACT_DIR / "failure_xgboost.json"))
            self._forest = joblib.load(ARTIFACT_DIR / "anomaly_iforest.joblib")
            self._forest.n_jobs = 1  # small per-tick batches: thread start-up costs more than it saves
            self.available, self.reason = True, "loaded"
        except ImportError as error:
            self.reason = f"ML libraries not installed ({error.name})"
        except FileNotFoundError:
            self.reason = "no trained artifacts; run: python -m app.ml.pipeline sim"
        except Exception as error:  # noqa: BLE001
            self.reason = f"could not load models: {error}"
            logger.warning("Online scorer disabled: %s", error)

    def score(self, rows: list[dict[str, float]]) -> list[Score]:
        np, xgb = self._np, self._xgb
        x = np.array([[row[name] for name in FEATURE_NAMES] for row in rows], dtype=np.float32)
        matrix = xgb.DMatrix(x, feature_names=FEATURE_NAMES)
        rul = np.clip(self._rul.predict(matrix), 0, self.meta["rul_cap_hours"])
        failure = self._failure.predict(matrix)
        anomaly_x = np.array([[row[name] for name in ANOMALY_FEATURES] for row in rows], dtype=np.float32)
        anomaly = -self._forest.score_samples(anomaly_x)
        threshold = self.meta["anomaly_threshold"]
        return [
            Score(float(r), float(p), float(a), bool(a >= threshold))
            for r, p, a in zip(rul, failure, anomaly, strict=True)
        ]

    def explain(self, row: dict[str, float], benchmark: dict | None = None) -> dict:
        """Exact TreeSHAP contributions for one RUL prediction (XGBoost built-in)."""
        np, xgb = self._np, self._xgb
        x = np.array([[row[name] for name in FEATURE_NAMES]], dtype=np.float32)
        contribs = self._rul.predict(xgb.DMatrix(x, feature_names=FEATURE_NAMES), pred_contribs=True)[0]
        ranked = sorted(zip(FEATURE_NAMES, contribs[:-1], x[0], strict=True), key=lambda c: -abs(c[1]))
        return {
            "method": "xgboost.pred_contribs",
            "base_value": round(float(contribs[-1]), 2),
            "unit": "hours of remaining life",
            "contributions": [
                {"feature": f, "label": feature_label(f), "shap": round(float(s), 3), "value": round(float(v), 3)}
                for f, s, v in ranked[:TOP_CONTRIBUTIONS]
            ],
            "other_features_shap": round(float(sum(s for _, s, _ in ranked[TOP_CONTRIBUTIONS:])), 3),
            "benchmark": benchmark,
        }
