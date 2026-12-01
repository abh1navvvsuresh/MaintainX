"""Intelligence endpoints: model registry, risk, predictions, anomalies, explanations."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.deps import CurrentUser, DbSession
from app.schemas.ml import (
    AnomalyOut,
    ExplanationOut,
    GlobalImportance,
    MachinePredictions,
    MlOverview,
    ModelDetail,
    ModelSummary,
    RiskRow,
    RiskTrend,
)
from app.services import ml as ml_service

router = APIRouter(prefix="/ml", tags=["intelligence"])


@router.get("/overview", response_model=MlOverview)
def overview(user: CurrentUser, db: DbSession) -> MlOverview:
    return ml_service.overview(db, user.organization_id)


@router.get("/models", response_model=list[ModelSummary])
def list_models(_: CurrentUser, db: DbSession, include_archived: bool = False) -> list[ModelSummary]:
    return ml_service.list_models(db, include_archived)


@router.get("/models/{model_id}", response_model=ModelDetail)
def get_model(model_id: int, _: CurrentUser, db: DbSession) -> ModelDetail:
    return ml_service.get_model(db, model_id)


@router.get("/risk", response_model=list[RiskRow])
def risk_ranking(user: CurrentUser, db: DbSession) -> list[RiskRow]:
    return ml_service.risk_ranking(db, user.organization_id)


@router.get("/risk-trend", response_model=RiskTrend)
def risk_trend(user: CurrentUser, db: DbSession, hours: Annotated[int, Query(ge=1, le=720)] = 72) -> RiskTrend:
    return ml_service.risk_trend(db, user.organization_id, hours)


@router.get("/anomalies", response_model=list[AnomalyOut])
def anomalies(
    user: CurrentUser,
    db: DbSession,
    days: Annotated[int, Query(ge=1, le=90)] = 7,
    machine: Annotated[str | None, Query(max_length=20)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> list[AnomalyOut]:
    return ml_service.list_anomalies(db, user.organization_id, days, machine, limit)


@router.get("/explanations/global", response_model=GlobalImportance | None)
def global_importance(_: CurrentUser, db: DbSession) -> GlobalImportance | None:
    return ml_service.global_importance(db)


@router.get("/explanations", response_model=list[ExplanationOut])
def explanations(user: CurrentUser, db: DbSession) -> list[ExplanationOut]:
    return ml_service.explanations(db, user.organization_id)


@router.get("/machines/{code}/predictions", response_model=MachinePredictions)
def machine_predictions(
    code: str, user: CurrentUser, db: DbSession, hours: Annotated[int, Query(ge=1, le=2160)] = 168
) -> MachinePredictions:
    return ml_service.machine_predictions(db, user.organization_id, code, hours)
