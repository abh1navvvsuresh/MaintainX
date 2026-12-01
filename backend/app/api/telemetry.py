"""Live telemetry: simulator control, the WebSocket feed and data-source status."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal

import jwt
from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbSession, require_roles
from app.core.config import BACKEND_DIR, get_settings
from app.core.errors import AppError, ConflictError, NotFoundError
from app.core.security import Role
from app.models import AuditLog, Machine, SensorReading, User
from app.telemetry.runtime import TelemetryRuntime
from app.telemetry.simulator import FAULTS

router = APIRouter(prefix="/telemetry", tags=["telemetry"])
settings = get_settings()
WS_TICKET_SECONDS = 60


class RuntimeUnavailable(AppError):
    status_code = 503
    code = "telemetry_unavailable"


def get_runtime(request: Request) -> TelemetryRuntime:
    runtime = getattr(request.app.state, "telemetry", None)
    if runtime is None:
        raise RuntimeUnavailable("The telemetry runtime is not running in this process")
    return runtime


Runtime = Annotated[TelemetryRuntime, Depends(get_runtime)]
# Anyone signed in can watch; changing the simulation needs an operational role.
Operator = Annotated[User, Depends(require_roles(Role.ADMIN, Role.OPS_MANAGER, Role.ENGINEER))]


class ConfigUpdate(BaseModel):
    tick_seconds: float = Field(ge=0.2, le=10)


class FaultRequest(BaseModel):
    fault: str
    severity: float = Field(default=0.6, ge=0.05, le=1.0)


class ParameterUpdate(BaseModel):
    load_setpoint: float | None = Field(default=None, ge=0, le=110)
    temperature_offset: float = Field(default=0.0, ge=-30, le=60)


def _audit(db, user: User, action: str, entity_id: str | None = None, details: dict | None = None) -> None:  # type: ignore[no-untyped-def]
    db.add(AuditLog(organization_id=user.organization_id, user_id=user.id, action=action,
                    entity_type="simulator", entity_id=entity_id, details=details))


def _machine(runtime: TelemetryRuntime, db, user: User, code: str):  # type: ignore[no-untyped-def]
    sim = runtime.simulator.machines.get(code.upper())
    owned = sim and db.scalar(select(Machine.id).where(Machine.id == sim.machine_id, Machine.organization_id == user.organization_id))
    if not sim or not owned:
        raise NotFoundError(f"'{code}' is not a simulated machine")
    return sim


@router.get("/simulator")
def simulator_status(_: CurrentUser, runtime: Runtime) -> dict[str, Any]:
    return runtime.status()


@router.post("/simulator/{action}")
def simulator_action(action: Literal["start", "pause", "reset"], user: Operator, runtime: Runtime, db: DbSession) -> dict[str, Any]:
    if action == "start":
        runtime.running = True
    elif action == "pause":
        runtime.running = False
    else:
        runtime.running = False
        runtime.reset()
    _audit(db, user, f"simulator.{action}")
    return runtime.status()


@router.patch("/simulator")
def simulator_config(body: ConfigUpdate, user: Operator, runtime: Runtime, db: DbSession) -> dict[str, Any]:
    runtime.tick_seconds = body.tick_seconds
    _audit(db, user, "simulator.config", details=body.model_dump())
    return runtime.status()


@router.post("/simulator/machines/{code}/fault")
def inject_fault(code: str, body: FaultRequest, user: Operator, runtime: Runtime, db: DbSession) -> dict[str, Any]:
    sim = _machine(runtime, db, user, code)
    if body.fault not in FAULTS:
        raise ConflictError(f"Unknown fault '{body.fault}'")
    try:
        runtime.simulator.inject_fault(sim.code, body.fault, body.severity)
    except ValueError as error:
        raise ConflictError(str(error)) from error
    _audit(db, user, "simulator.inject_fault", sim.code, body.model_dump())
    return runtime.status()


@router.delete("/simulator/machines/{code}/fault")
def clear_fault(code: str, user: Operator, runtime: Runtime, db: DbSession) -> dict[str, Any]:
    sim = _machine(runtime, db, user, code)
    runtime.simulator.clear_fault(sim.code)
    _audit(db, user, "simulator.clear_fault", sim.code)
    return runtime.status()


@router.patch("/simulator/machines/{code}")
def set_parameters(code: str, body: ParameterUpdate, user: Operator, runtime: Runtime, db: DbSession) -> dict[str, Any]:
    sim = _machine(runtime, db, user, code)
    sim.load_setpoint, sim.temperature_offset = body.load_setpoint, body.temperature_offset
    _audit(db, user, "simulator.parameters", sim.code, body.model_dump())
    return runtime.status()


@router.get("/sources")
def data_sources(user: CurrentUser, db: DbSession, request: Request) -> dict[str, Any]:
    """Where telemetry comes from and how much of it there is."""
    machine_ids = select(Machine.id).where(Machine.organization_id == user.organization_id)
    rows = db.execute(
        select(SensorReading.source, func.count(), func.count(func.distinct(SensorReading.machine_id)),
               func.min(SensorReading.ts), func.max(SensorReading.ts))
        .where(SensorReading.machine_id.in_(machine_ids))
        .group_by(SensorReading.source)
    ).all()
    runtime = getattr(request.app.state, "telemetry", None)

    def as_utc(value):  # type: ignore[no-untyped-def]
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
        return value.replace(tzinfo=UTC) if value and value.tzinfo is None else value

    manifest_path = BACKEND_DIR / "data" / "manifest.json"
    return {
        "stream": {
            "backend": runtime.bus.backend if runtime else "disabled",
            "running": bool(runtime and runtime.running),
            "last_event_at": runtime.last_event_at if runtime else None,
        },
        "sources": [
            {"source": source, "readings": count, "machines": machines, "first_at": as_utc(first), "last_at": as_utc(last)}
            for source, count, machines, first, last in rows
        ],
        "datasets": json.loads(manifest_path.read_text()) if manifest_path.exists() else {},
    }


# ---------- WebSocket ----------

@router.get("/ws-ticket")
def ws_ticket(user: CurrentUser) -> dict[str, Any]:
    """Short-lived, single-purpose token for opening the WebSocket. The session cookie is
    httpOnly and scoped to the web origin, so the socket authenticates with this instead."""
    expires = datetime.now(UTC) + timedelta(seconds=WS_TICKET_SECONDS)
    token = jwt.encode({"sub": str(user.id), "aud": "telemetry-ws", "exp": expires}, settings.secret_key, algorithm=settings.jwt_algorithm)
    return {"ticket": token, "expires_in": WS_TICKET_SECONDS}


@router.websocket("/ws")
async def telemetry_socket(websocket: WebSocket, ticket: str = "") -> None:
    try:
        jwt.decode(ticket, settings.secret_key, algorithms=[settings.jwt_algorithm], audience="telemetry-ws")
    except jwt.PyJWTError:
        await websocket.close(code=4401)
        return
    runtime: TelemetryRuntime | None = getattr(websocket.app.state, "telemetry", None)
    if runtime is None:
        await websocket.close(code=4503)
        return
    await websocket.accept()
    queue = runtime.subscribe()

    async def drain_client() -> None:
        while True:  # the feed is one-way; this only notices the client going away
            await websocket.receive_text()

    receiver = asyncio.create_task(drain_client())
    try:
        await websocket.send_json({"type": "hello", "running": runtime.running, "tick_seconds": runtime.tick_seconds})
        while not receiver.done():
            try:
                message = await asyncio.wait_for(queue.get(), timeout=15)
            except TimeoutError:
                message = {"type": "heartbeat", "running": runtime.running}
            await websocket.send_text(json.dumps(message, default=str))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        receiver.cancel()
        runtime.unsubscribe(queue)
