"""System status: integrations, data drift and Prometheus metrics."""

from __future__ import annotations

import math
from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbSession, require_roles
from app.core.config import BACKEND_DIR, get_settings
from app.core.security import Role
from app.database.session import get_session_factory, utcnow
from app.models import AgentExecution, Alert, Machine, ModelVersion, SensorReading, User
from app.rag.index import KnowledgeIndex, get_index
from app.telemetry.features import SENSOR_LABELS, residuals
from app.telemetry.profiles import SENSOR_KEYS, EquipmentType

router = APIRouter(prefix="/system", tags=["system"])
metrics_router = APIRouter()
Admin = Annotated[User, Depends(require_roles(Role.ADMIN, Role.OPS_MANAGER))]


@router.get("/integrations")
def integrations(request: Request, user: Admin, db: DbSession, index: Annotated[KnowledgeIndex, Depends(get_index)]) -> list[dict[str, Any]]:
    settings = get_settings()
    out = []

    from app.agents.llm import get_provider

    llm = get_provider().status()
    out.append({"key": "llm", "name": "Language model", "status": "connected" if llm.available else "demo",
                "detail": llm.detail if llm.available else "Demo mode: set LLM_PROVIDER=anthropic and Anthropic credentials to use Claude.",
                "value": llm.model})

    runtime = getattr(request.app.state, "telemetry", None)
    if settings.redis_url:
        try:
            import redis

            redis.from_url(settings.redis_url, socket_timeout=2).ping()
            out.append({"key": "redis", "name": "Redis", "status": "connected", "detail": "Telemetry stream and rate limits", "value": None})
        except Exception as error:  # noqa: BLE001
            out.append({"key": "redis", "name": "Redis", "status": "error", "detail": str(error)[:200], "value": None})
    else:
        out.append({"key": "redis", "name": "Redis", "status": "not_configured",
                    "detail": "REDIS_URL is not set: telemetry uses an in-process queue and rate limits are per process.", "value": None})
    out.append({"key": "telemetry", "name": "Telemetry stream", "status": "connected" if runtime else "disabled",
                "detail": f"{runtime.bus.backend}, {'running' if runtime.running else 'paused'}" if runtime else "Runtime disabled in this process",
                "value": None})

    try:
        kb = index.status()
        out.append({"key": "qdrant", "name": "Vector store (Qdrant)", "status": "connected" if kb["dense_available"] else "degraded",
                    "detail": f"{kb['chunks_indexed']} passages; search mode {kb['effective_mode']}" + (f" ({kb['degraded_reason']})" if kb["degraded_reason"] else ""),
                    "value": kb["embedding_model"]})
    except Exception as error:  # noqa: BLE001
        out.append({"key": "qdrant", "name": "Vector store (Qdrant)", "status": "error", "detail": str(error)[:200], "value": None})

    models = db.scalar(select(func.count()).select_from(ModelVersion).where(ModelVersion.stage != "archived")) or 0
    mlflow_db = BACKEND_DIR / "mlflow.db"
    out.append({"key": "mlflow", "name": "MLflow tracking", "status": "connected" if mlflow_db.exists() else "not_configured",
                "detail": f"{models} registered model versions; browse with: mlflow ui --backend-store-uri sqlite:///mlflow.db",
                "value": None})
    out.append({"key": "database", "name": "Database", "status": "connected",
                "detail": "SQLite (local development)" if settings.is_sqlite else "PostgreSQL + TimescaleDB", "value": None})
    out.append({"key": "langfuse", "name": "Langfuse tracing", "status": "not_integrated",
                "detail": "Not integrated. Agent steps, tool calls and retrievals are recorded in the Agent Control Center instead.",
                "value": None})
    return out


def _psi(reference: list[float], current: list[float], bins: int = 10) -> float:
    """Population Stability Index with quantile bins taken from the reference sample."""
    ordered = sorted(reference)
    edges = [ordered[int(len(ordered) * i / bins)] for i in range(1, bins)]

    def shares(values: list[float]) -> list[float]:
        counts = [0] * bins
        for v in values:
            counts[sum(v > e for e in edges)] += 1
        return [max(c / len(values), 1e-4) for c in counts]

    ref, cur = shares(reference), shares(current)
    return sum((c - r) * math.log(c / r) for r, c in zip(ref, cur, strict=True))


@router.get("/drift")
def drift(user: CurrentUser, db: DbSession, hours: Annotated[int, Query(ge=1, le=168)] = 24) -> dict[str, Any]:
    """Data drift of live simulated telemetry: the load-compensated residuals of the last
    `hours` against the preceding seven days, per sensor (Population Stability Index)."""
    now = utcnow()
    split, start = now - timedelta(hours=hours), now - timedelta(hours=hours) - timedelta(days=7)
    rows = db.execute(
        select(SensorReading, Machine.equipment_type).join(Machine, Machine.id == SensorReading.machine_id)
        .where(Machine.organization_id == user.organization_id, SensorReading.source == "simulated", SensorReading.speed_rpm > 0,
               SensorReading.ts >= start, Machine.equipment_type != EquipmentType.TURBOFAN.value)
    ).all()
    reference: dict[str, list[float]] = {s: [] for s in SENSOR_KEYS}
    current: dict[str, list[float]] = {s: [] for s in SENSOR_KEYS}
    for reading, equipment_type in rows:
        z = residuals(equipment_type, {k: getattr(reading, k) for k in (*SENSOR_KEYS, "load_pct")})
        target = current if reading.ts >= split else reference
        for sensor in SENSOR_KEYS:
            target[sensor].append(z[sensor])
    results = []
    for sensor in SENSOR_KEYS:
        ref, cur = reference[sensor], current[sensor]
        if len(ref) < 200 or len(cur) < 50:
            results.append({"sensor": sensor, "label": SENSOR_LABELS[sensor], "psi": None, "status": "insufficient_data",
                            "reference_n": len(ref), "current_n": len(cur)})
            continue
        psi = _psi(ref, cur)
        results.append({"sensor": sensor, "label": SENSOR_LABELS[sensor], "psi": round(psi, 4),
                        "status": "stable" if psi < 0.1 else "moderate" if psi < 0.25 else "significant",
                        "reference_n": len(ref), "current_n": len(cur),
                        "reference_mean": round(sum(ref) / len(ref), 2), "current_mean": round(sum(cur) / len(cur), 2)})
    return {"window_hours": hours, "reference_days": 7, "computed_at": now, "sensors": results,
            "method": "Population Stability Index on load-compensated residuals (10 quantile bins). <0.1 stable, 0.1-0.25 moderate, >0.25 significant.",
            "note": "Injected faults show up here as drift by design. Evidently is not used; this is computed in-house."}


@metrics_router.get("/metrics", include_in_schema=False)
def metrics(request: Request, session_factory: Annotated[Any, Depends(get_session_factory)]) -> PlainTextResponse:
    runtime = getattr(request.app.state, "telemetry", None)
    with session_factory() as db:
        gauges = {
            "maintainx_alerts_active": db.scalar(select(func.count()).select_from(Alert).where(Alert.status.in_(("open", "acknowledged")))) or 0,
            "maintainx_investigations_awaiting_approval": db.scalar(select(func.count()).select_from(AgentExecution).where(AgentExecution.status == "awaiting_approval")) or 0,
            "maintainx_investigations_running": db.scalar(select(func.count()).select_from(AgentExecution).where(AgentExecution.status.in_(("queued", "running")))) or 0,
        }
    if runtime is not None:
        gauges["maintainx_simulator_running"] = int(runtime.running)
        gauges["maintainx_simulator_ticks"] = runtime.simulator.step_count
    return PlainTextResponse(request.app.state.metrics.render(gauges), media_type="text/plain; version=0.0.4")
