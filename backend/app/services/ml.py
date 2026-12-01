"""Read-side of the ML layer. The API never runs a model: the batch pipeline
(app.ml.pipeline) writes predictions, anomalies and model versions, and these functions
only read them. That keeps torch/xgboost out of the API process."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.database.session import utcnow
from app.models import Anomaly, Machine, ModelVersion, Prediction
from app.repositories import machines as machine_repo
from app.schemas.ml import (
    AnomalyOut,
    ExplanationOut,
    GlobalImportance,
    MachinePredictions,
    MlOverview,
    ModelDetail,
    ModelSummary,
    PredictionPoint,
    RiskRow,
    RiskTrend,
    RiskTrendPoint,
)
from app.services.machines import equipment_label

# Failure-probability bands used everywhere risk is shown or filtered.
RISK_BANDS = (("critical", 0.70), ("high", 0.40), ("medium", 0.15), ("low", 0.0))
RISK_LABELS = {"critical": "Critical", "high": "High", "medium": "Medium", "low": "Low"}


def risk_level(failure_probability: float | None) -> str | None:
    if failure_probability is None:
        return None
    return next(level for level, floor in RISK_BANDS if failure_probability >= floor)


def _summary(model: ModelVersion) -> ModelSummary:
    metrics = model.metrics or {}
    return ModelSummary(
        id=model.id, name=model.name, version=model.version, task=model.task, algorithm=model.algorithm,
        dataset=model.dataset, dataset_version=metrics.get("dataset_version"), stage=model.stage,
        trained_at=model.trained_at, mlflow_run_id=model.mlflow_run_id,
        test_metrics=metrics.get("test"), validation_metrics=metrics.get("validation"),
        protocol=metrics.get("protocol"),
    )


def list_models(db: Session, include_archived: bool = False) -> list[ModelSummary]:
    stmt = select(ModelVersion).order_by(ModelVersion.task, ModelVersion.name, ModelVersion.trained_at.desc())
    if not include_archived:
        stmt = stmt.where(ModelVersion.stage != "archived")
    return [_summary(m) for m in db.scalars(stmt)]


def get_model(db: Session, model_id: int) -> ModelDetail:
    model = db.get(ModelVersion, model_id)
    if model is None:
        raise NotFoundError("Model version was not found")
    metrics = model.metrics or {}
    return ModelDetail(
        **_summary(model).model_dump(), params=metrics.get("params") or {}, evaluation=metrics.get("evaluation") or {}
    )


def _latest_predictions(db: Session, org_id: int) -> list[tuple[Prediction, ModelVersion, Machine]]:
    latest = (
        select(Prediction.machine_id, func.max(Prediction.ts).label("ts"))
        .join(Machine, Machine.id == Prediction.machine_id)
        .where(Machine.organization_id == org_id)
        .group_by(Prediction.machine_id)
        .subquery()
    )
    return list(
        db.execute(
            select(Prediction, ModelVersion, Machine)
            .join(latest, (Prediction.machine_id == latest.c.machine_id) & (Prediction.ts == latest.c.ts))
            .join(ModelVersion, ModelVersion.id == Prediction.model_version_id)
            .join(Machine, Machine.id == Prediction.machine_id)
        ).all()
    )


def machine_ids_at_risk(db: Session, org_id: int, level: str) -> list[int]:
    return [m.id for p, _, m in _latest_predictions(db, org_id) if risk_level(p.failure_probability) == level]


def risk_ranking(db: Session, org_id: int) -> list[RiskRow]:
    rows = [
        RiskRow(
            machine_code=machine.code, machine_name=machine.name, equipment_label=equipment_label(machine.equipment_type),
            criticality=machine.criticality, status=machine.status,
            failure_probability=p.failure_probability, rul_hours=p.rul_hours, health_score=p.health_score,
            risk_level=risk_level(p.failure_probability), scored_at=p.ts, model_name=mv.name, model_version=mv.version,
        )
        for p, mv, machine in _latest_predictions(db, org_id)
    ]
    return sorted(rows, key=lambda r: (-(r.failure_probability or 0), r.rul_hours or 1e9))


def overview(db: Session, org_id: int) -> MlOverview:
    ranking = risk_ranking(db, org_id)
    total = db.scalar(select(func.count()).select_from(Machine).where(Machine.organization_id == org_id)) or 0
    machine_ids = select(Machine.id).where(Machine.organization_id == org_id)
    now = utcnow()

    def anomalies_since(delta: timedelta) -> int:
        return db.scalar(
            select(func.count()).select_from(Anomaly).where(Anomaly.machine_id.in_(machine_ids), Anomaly.ts >= now - delta)
        ) or 0

    counts = {level: 0 for level, _ in RISK_BANDS}
    for row in ranking:
        if row.risk_level:
            counts[row.risk_level] += 1
    return MlOverview(
        models_registered=db.scalar(select(func.count()).select_from(ModelVersion).where(ModelVersion.stage != "archived")) or 0,
        machines_total=total,
        machines_scored=len(ranking),
        risk_counts=[{"key": level, "label": RISK_LABELS[level], "count": counts[level]} for level, _ in RISK_BANDS],
        anomalies_24h=anomalies_since(timedelta(hours=24)),
        anomalies_7d=anomalies_since(timedelta(days=7)),
        unscored_reason=(
            "Only machines whose telemetry replays the benchmark the models were trained on are scored. "
            "Machines with simulated telemetry get models of their own in phase 3."
        ) if len(ranking) < total else None,
    )


def machine_predictions(db: Session, org_id: int, code: str, hours: int) -> MachinePredictions:
    machine = machine_repo.get_machine_by_code(db, org_id, code)
    if machine is None:
        raise NotFoundError(f"Machine '{code}' was not found")
    since = utcnow() - timedelta(hours=hours)
    rows = db.scalars(
        select(Prediction).where(Prediction.machine_id == machine.id, Prediction.ts >= since).order_by(Prediction.ts)
    ).all()
    explained = db.execute(
        select(Prediction, ModelVersion)
        .join(ModelVersion, ModelVersion.id == Prediction.model_version_id)
        .where(Prediction.machine_id == machine.id, Prediction.shap_values.is_not(None))
        .order_by(Prediction.ts.desc())
        .limit(1)
    ).first()
    explanation = None
    if explained:
        prediction, model = explained
        explanation = ExplanationOut(
            machine_code=machine.code, machine_name=machine.name, scored_at=prediction.ts,
            predicted_rul=prediction.rul_hours, model_name=model.name, model_version=model.version,
            **{k: prediction.shap_values.get(k) for k in ("method", "base_value", "unit", "contributions", "other_features_shap", "benchmark")},
        )
    return MachinePredictions(
        machine_code=machine.code,
        points=[
            PredictionPoint(ts=p.ts, rul_hours=p.rul_hours, failure_probability=p.failure_probability, health_score=p.health_score)
            for p in rows
        ],
        explanation=explanation,
    )


def list_anomalies(db: Session, org_id: int, days: int, code: str | None, limit: int) -> list[AnomalyOut]:
    stmt = (
        select(Anomaly, Machine, ModelVersion)
        .join(Machine, Machine.id == Anomaly.machine_id)
        .outerjoin(ModelVersion, ModelVersion.id == Anomaly.model_version_id)
        .where(Machine.organization_id == org_id, Anomaly.ts >= utcnow() - timedelta(days=days))
        .order_by(Anomaly.ts.desc())
        .limit(limit)
    )
    if code:
        stmt = stmt.where(func.lower(Machine.code) == code.lower())
    return [
        AnomalyOut(
            id=a.id, machine_code=m.code, machine_name=m.name, ts=a.ts, score=a.score, sensor=a.sensor,
            description=a.description, model_name=mv.name if mv else None,
            threshold=((mv.metrics or {}).get("params") or {}).get("threshold") if mv else None,
        )
        for a, m, mv in db.execute(stmt)
    ]


def global_importance(db: Session) -> GlobalImportance | None:
    model = db.scalar(
        select(ModelVersion).where(ModelVersion.name == "rul-xgboost", ModelVersion.stage == "production")
        .order_by(ModelVersion.trained_at.desc())
    )
    data = ((model.metrics or {}).get("evaluation") or {}).get("global_shap") if model else None
    if not model or not data:
        return None
    return GlobalImportance(model_name=model.name, model_version=model.version, dataset=model.dataset, **data)


def explanations(db: Session, org_id: int) -> list[ExplanationOut]:
    out = []
    for row in risk_ranking(db, org_id):
        explanation = machine_predictions(db, org_id, row.machine_code, hours=1).explanation
        if explanation:
            out.append(explanation)
    return out


def risk_trend(db: Session, org_id: int, hours: int) -> RiskTrend:
    """Hourly fleet risk: mean failure probability and how many machines were high-risk."""
    since = utcnow() - timedelta(hours=hours)
    rows = db.execute(
        select(Prediction.ts, Prediction.failure_probability)
        .join(Machine, Machine.id == Prediction.machine_id)
        .where(Machine.organization_id == org_id, Prediction.ts >= since, Prediction.failure_probability.is_not(None))
    ).all()
    buckets: dict[datetime, list[float]] = {}
    for ts, probability in rows:
        key = ts.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
        buckets.setdefault(key, []).append(probability)
    high = dict(RISK_BANDS)["high"]
    return RiskTrend(
        hours=hours,
        points=[
            RiskTrendPoint(
                ts=key, mean_failure_probability=round(sum(values) / len(values), 4),
                machines_high_risk=sum(1 for v in values if v >= high), machines_scored=len(values),
            )
            for key, values in sorted(buckets.items())
        ],
    )
