from datetime import datetime
from typing import Any

from pydantic import BaseModel

from app.schemas.common import CountItem


class ModelSummary(BaseModel):
    id: int
    name: str
    version: str
    task: str
    algorithm: str
    dataset: str | None
    dataset_version: str | None
    stage: str  # production (scores the fleet) | benchmark (comparison only) | archived
    trained_at: datetime | None
    mlflow_run_id: str | None
    # Measured on held-out data by app.ml.train; never entered by hand.
    test_metrics: dict[str, Any] | None
    validation_metrics: dict[str, Any] | None
    protocol: str | None


class ModelDetail(ModelSummary):
    params: dict[str, Any]
    evaluation: dict[str, Any]


class RiskRow(BaseModel):
    machine_code: str
    machine_name: str
    equipment_label: str
    criticality: str
    status: str
    failure_probability: float | None
    rul_hours: float | None
    health_score: float | None
    risk_level: str | None
    scored_at: datetime
    model_name: str
    model_version: str


class MlOverview(BaseModel):
    models_registered: int
    machines_total: int
    machines_scored: int
    risk_counts: list[CountItem]
    anomalies_24h: int
    anomalies_7d: int
    unscored_reason: str | None


class PredictionPoint(BaseModel):
    ts: datetime
    rul_hours: float | None
    failure_probability: float | None
    health_score: float | None


class Contribution(BaseModel):
    feature: str
    label: str
    shap: float
    value: float


class ExplanationOut(BaseModel):
    machine_code: str
    machine_name: str
    scored_at: datetime
    predicted_rul: float | None
    model_name: str
    model_version: str
    method: str | None
    base_value: float | None
    unit: str | None
    contributions: list[Contribution] | None
    other_features_shap: float | None
    benchmark: dict[str, Any] | None  # ground truth, when the machine replays a benchmark unit


class MachinePredictions(BaseModel):
    machine_code: str
    points: list[PredictionPoint]
    explanation: ExplanationOut | None


class AnomalyOut(BaseModel):
    id: int
    machine_code: str
    machine_name: str
    ts: datetime
    score: float
    sensor: str | None
    description: str | None
    model_name: str | None
    threshold: float | None


class ImportanceItem(BaseModel):
    feature: str
    label: str
    mean_abs_shap: float


class GlobalImportance(BaseModel):
    model_name: str
    model_version: str
    dataset: str | None
    method: str
    rows: int
    features: list[ImportanceItem]


class RiskTrendPoint(BaseModel):
    ts: datetime
    mean_failure_probability: float
    machines_high_risk: int
    machines_scored: int


class RiskTrend(BaseModel):
    hours: int
    points: list[RiskTrendPoint]
