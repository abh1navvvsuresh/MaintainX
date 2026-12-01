"""Alerts, agent investigations, the maintenance copilot and organization settings."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.agents.graph import AGENT_LABELS, EDGES, NODES
from app.agents.service import AgentService, get_agent_service
from app.api.deps import CurrentUser, DbSession, require_roles
from app.core.errors import ConflictError, NotFoundError
from app.core.security import Role
from app.database.session import get_session_factory, utcnow
from app.models import (
    AgentExecution,
    AgentMessage,
    Alert,
    ApprovalRecord,
    AuditLog,
    CopilotMessage,
    Machine,
    ModelVersion,
    Prediction,
    Technician,
    User,
    WorkOrder,
)
from app.rag.index import KnowledgeIndex, get_index
from app.repositories import machines as machine_repo
from app.services import copilot as copilot_service
from app.services import settings as settings_service
from app.services.machines import equipment_label

alerts_router = APIRouter(prefix="/alerts", tags=["alerts"])
agents_router = APIRouter(prefix="/agents", tags=["agents"])
copilot_router = APIRouter(prefix="/copilot", tags=["copilot"])
settings_router = APIRouter(prefix="/settings", tags=["administration"])

Operator = Annotated[User, Depends(require_roles(Role.ADMIN, Role.OPS_MANAGER, Role.ENGINEER))]
Reviewer = Annotated[User, Depends(require_roles(Role.ADMIN, Role.ENGINEER))]
FieldStaff = Annotated[User, Depends(require_roles(Role.ADMIN, Role.OPS_MANAGER, Role.ENGINEER, Role.TECHNICIAN))]
Admin = Annotated[User, Depends(require_roles(Role.ADMIN))]
Agents = Annotated[AgentService, Depends(get_agent_service)]

SEVERITIES = ["low", "medium", "high", "critical"]
RESOLUTIONS = ("repaired", "false_alarm", "duplicate", "monitoring")


def _audit(db, user: User, action: str, entity_type: str, entity_id: Any, details: dict | None = None) -> None:  # type: ignore[no-untyped-def]
    db.add(AuditLog(organization_id=user.organization_id, user_id=user.id, action=action, entity_type=entity_type,
                    entity_id=str(entity_id), details=details))


# =====================================================================================
# Alerts
# =====================================================================================

def _alert_row(alert: Alert, machine: Machine, investigation: AgentExecution | None, work_order: WorkOrder | None,
               assignee: str | None) -> dict:
    evidence = alert.evidence or {}
    return {
        "id": alert.id, "title": alert.title, "category": alert.category, "severity": alert.severity, "status": alert.status,
        "risk_score": alert.risk_score, "created_at": alert.created_at, "acknowledged_at": alert.acknowledged_at,
        "resolved_at": alert.resolved_at, "resolution": alert.resolution, "description": evidence.get("description"),
        "data_source": evidence.get("data_source"), "prediction": evidence.get("prediction"),
        "machine": {"code": machine.code, "name": machine.name, "equipment_type": machine.equipment_type,
                    "equipment_label": equipment_label(machine.equipment_type), "criticality": machine.criticality},
        "assignee": assignee,
        "investigation": {"id": investigation.id, "status": investigation.status, "confidence": investigation.confidence} if investigation else None,
        "work_order": {"id": work_order.id, "code": work_order.code, "approval_status": work_order.approval_status,
                       "completion_status": work_order.completion_status} if work_order else None,
    }


def _owned_alert(db, user: User, alert_id: int) -> Alert:  # type: ignore[no-untyped-def]
    alert = db.get(Alert, alert_id)
    if alert is None or alert.organization_id != user.organization_id:
        raise NotFoundError("Alert was not found")
    return alert


def _decorate(db, alerts: list[Alert]) -> list[dict]:  # type: ignore[no-untyped-def]
    ids = [a.id for a in alerts]
    machines = {m.id: m for m in db.scalars(select(Machine).where(Machine.id.in_({a.machine_id for a in alerts})))}
    investigations: dict[int, AgentExecution] = {}
    for ex in db.scalars(select(AgentExecution).where(AgentExecution.alert_id.in_(ids)).order_by(AgentExecution.id)):
        investigations[ex.alert_id] = ex  # latest wins
    work_orders: dict[int, WorkOrder] = {}
    for wo in db.scalars(select(WorkOrder).where(WorkOrder.alert_id.in_(ids)).order_by(WorkOrder.id)):
        work_orders[wo.alert_id] = wo
    users = dict(db.execute(select(User.id, User.full_name).where(User.id.in_({a.assigned_to_user_id for a in alerts if a.assigned_to_user_id}))).all())
    return [_alert_row(a, machines[a.machine_id], investigations.get(a.id), work_orders.get(a.id), users.get(a.assigned_to_user_id)) for a in alerts]


@alerts_router.get("")
def list_alerts(
    user: CurrentUser, db: DbSession,
    status: Annotated[str | None, Query()] = None,
    severity: Annotated[str | None, Query()] = None,
    category: Annotated[str | None, Query()] = None,
    machine: Annotated[str | None, Query(max_length=20)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> dict[str, Any]:
    stmt = select(Alert).where(Alert.organization_id == user.organization_id)
    if status == "active":
        stmt = stmt.where(Alert.status.in_(("open", "acknowledged")))
    elif status:
        stmt = stmt.where(Alert.status == status)
    if severity:
        stmt = stmt.where(Alert.severity == severity)
    if category:
        stmt = stmt.where(Alert.category == category)
    if machine:
        stmt = stmt.join(Machine, Machine.id == Alert.machine_id).where(func.lower(Machine.code) == machine.lower())
    alerts = list(db.scalars(stmt.order_by(Alert.created_at.desc()).limit(limit)))
    counts = dict(db.execute(select(Alert.status, func.count()).where(Alert.organization_id == user.organization_id).group_by(Alert.status)).all())
    return {"items": _decorate(db, alerts), "counts": counts}


@alerts_router.get("/{alert_id}")
def get_alert(alert_id: int, user: CurrentUser, db: DbSession) -> dict[str, Any]:
    alert = _owned_alert(db, user, alert_id)
    row = _decorate(db, [alert])[0]
    machine = db.get(Machine, alert.machine_id)
    explained = db.execute(
        select(Prediction, ModelVersion).join(ModelVersion, ModelVersion.id == Prediction.model_version_id)
        .where(Prediction.machine_id == machine.id, Prediction.shap_values.is_not(None)).order_by(Prediction.ts.desc()).limit(1)
    ).first()
    row["evidence"] = alert.evidence
    row["resolution_note"] = alert.resolution_note
    row["shap"] = {**explained[0].shap_values, "model": f"{explained[1].name} {explained[1].version}", "scored_at": explained[0].ts} if explained else None
    row["investigations"] = [
        {"id": ex.id, "status": ex.status, "trigger": ex.trigger, "started_at": ex.started_at, "confidence": ex.confidence,
         "top_hypothesis": ((ex.diagnosis or {}).get("hypotheses") or [{}])[0].get("title"),
         "summary": ((ex.diagnosis or {}).get("narrative") or {}).get("summary"),
         "citations": ((ex.diagnosis or {}).get("plan") or {}).get("citations", [])}
        for ex in db.scalars(select(AgentExecution).where(AgentExecution.alert_id == alert.id).order_by(AgentExecution.id.desc()))
    ]
    return row


class AssignBody(BaseModel):
    user_id: int


class ResolveBody(BaseModel):
    resolution: Literal["repaired", "false_alarm", "duplicate", "monitoring"]
    note: str | None = Field(default=None, max_length=1000)


@alerts_router.post("/{alert_id}/acknowledge")
def acknowledge(alert_id: int, user: FieldStaff, db: DbSession) -> dict:
    alert = _owned_alert(db, user, alert_id)
    if alert.status != "open":
        raise ConflictError(f"Alert is already {alert.status}")
    alert.status, alert.acknowledged_at = "acknowledged", utcnow()
    alert.assigned_to_user_id = alert.assigned_to_user_id or user.id
    _audit(db, user, "alert.acknowledge", "alert", alert.id)
    db.flush()
    return _decorate(db, [alert])[0]


@alerts_router.post("/{alert_id}/assign")
def assign(alert_id: int, body: AssignBody, user: Operator, db: DbSession) -> dict:
    alert = _owned_alert(db, user, alert_id)
    assignee = db.get(User, body.user_id)
    if assignee is None or assignee.organization_id != user.organization_id or not assignee.is_active:
        raise NotFoundError("User was not found")
    alert.assigned_to_user_id = assignee.id
    _audit(db, user, "alert.assign", "alert", alert.id, {"user_id": assignee.id})
    db.flush()
    return _decorate(db, [alert])[0]


@alerts_router.post("/{alert_id}/escalate")
def escalate(alert_id: int, user: Operator, db: DbSession) -> dict:
    alert = _owned_alert(db, user, alert_id)
    if alert.status == "resolved":
        raise ConflictError("Resolved alerts cannot be escalated")
    index = SEVERITIES.index(alert.severity) if alert.severity in SEVERITIES else 1
    if index == len(SEVERITIES) - 1:
        raise ConflictError("Alert is already critical")
    alert.severity = SEVERITIES[index + 1]
    _audit(db, user, "alert.escalate", "alert", alert.id, {"severity": alert.severity})
    db.flush()
    return _decorate(db, [alert])[0]


@alerts_router.post("/{alert_id}/resolve")
def resolve(alert_id: int, body: ResolveBody, user: Operator, db: DbSession) -> dict:
    alert = _owned_alert(db, user, alert_id)
    if alert.status == "resolved":
        raise ConflictError("Alert is already resolved")
    alert.status, alert.resolved_at, alert.resolution, alert.resolution_note = "resolved", utcnow(), body.resolution, body.note
    _audit(db, user, "alert.resolve", "alert", alert.id, {"resolution": body.resolution})
    db.flush()
    return _decorate(db, [alert])[0]


@alerts_router.post("/{alert_id}/investigate", status_code=202)
def investigate(alert_id: int, user: Operator, db: DbSession, agents: Agents) -> dict:
    alert = _owned_alert(db, user, alert_id)
    execution_id, _ = agents.start(user.organization_id, alert.machine_id, alert_id=alert.id, trigger="manual", user_id=user.id)
    _audit(db, user, "agent.start", "agent_execution", execution_id, {"alert_id": alert.id})
    return {"execution_id": execution_id}


# =====================================================================================
# Agent investigations
# =====================================================================================

def _execution_row(ex: AgentExecution, machine: Machine | None, wo: WorkOrder | None) -> dict:
    diagnosis = ex.diagnosis or {}
    top = (diagnosis.get("hypotheses") or [None])[0]
    return {
        "id": ex.id, "status": ex.status, "current_stage": ex.current_stage, "trigger": ex.trigger, "alert_id": ex.alert_id,
        "machine": {"code": machine.code, "name": machine.name, "equipment_label": equipment_label(machine.equipment_type)} if machine else None,
        "confidence": ex.confidence, "top_hypothesis": top.get("title") if top else None, "fault_code": top.get("fault_code") if top else None,
        "low_confidence": (diagnosis.get("critique") or {}).get("low_confidence", False),
        "llm_mode": ex.llm_mode, "revisions": ex.revisions, "started_at": ex.started_at, "finished_at": ex.finished_at,
        "duration_seconds": ((ex.finished_at or utcnow()) - ex.started_at).total_seconds(), "error": ex.error,
        "work_order": {"id": wo.id, "code": wo.code, "approval_status": wo.approval_status, "completion_status": wo.completion_status} if wo else None,
    }


@agents_router.get("/graph")
def workflow_graph(_: CurrentUser) -> dict:
    return {"nodes": [{"id": n, "label": AGENT_LABELS[n]} for n in NODES],
            "edges": [{"source": s, "target": t, "label": label} for s, t, label in EDGES]}


@agents_router.get("/status")
def agent_status(user: CurrentUser, db: DbSession, agents: Agents) -> dict:
    status = agents.provider.status()
    counts = dict(db.execute(select(AgentExecution.status, func.count())
                             .where(AgentExecution.organization_id == user.organization_id).group_by(AgentExecution.status)).all())
    return {"provider": {"name": status.name, "model": status.model, "available": status.available, "detail": status.detail},
            "counts": counts,
            "auto_trigger_severities": settings_service.get_setting(db, user.organization_id, "agents.auto_trigger_severities")}


@agents_router.get("/executions")
def list_executions(
    user: CurrentUser, db: DbSession,
    status: Annotated[str | None, Query()] = None,
    machine: Annotated[str | None, Query(max_length=20)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[dict]:
    stmt = select(AgentExecution).where(AgentExecution.organization_id == user.organization_id)
    if status == "active":
        stmt = stmt.where(AgentExecution.status.in_(("queued", "running", "awaiting_approval")))
    elif status:
        stmt = stmt.where(AgentExecution.status == status)
    if machine:
        stmt = stmt.join(Machine, Machine.id == AgentExecution.machine_id).where(func.lower(Machine.code) == machine.lower())
    rows = list(db.scalars(stmt.order_by(AgentExecution.id.desc()).limit(limit)))
    machines = {m.id: m for m in db.scalars(select(Machine).where(Machine.id.in_({r.machine_id for r in rows})))}
    wos = {w.agent_execution_id: w for w in db.scalars(select(WorkOrder).where(WorkOrder.agent_execution_id.in_([r.id for r in rows])))}
    return [_execution_row(r, machines.get(r.machine_id), wos.get(r.id)) for r in rows]


@agents_router.get("/executions/{execution_id}")
def get_execution(execution_id: int, user: CurrentUser, db: DbSession) -> dict:
    ex = db.get(AgentExecution, execution_id)
    if ex is None or ex.organization_id != user.organization_id:
        raise NotFoundError("Investigation was not found")
    machine = db.get(Machine, ex.machine_id)
    wo = db.scalar(select(WorkOrder).where(WorkOrder.agent_execution_id == ex.id))
    row = _execution_row(ex, machine, wo)
    row["diagnosis"] = ex.diagnosis or {}
    row["messages"] = [
        {"id": m.id, "agent": m.agent, "agent_label": AGENT_LABELS.get(m.agent, m.agent.title()), "kind": m.kind,
         "content": m.content, "payload": m.payload, "duration_ms": m.duration_ms, "created_at": m.created_at}
        for m in db.scalars(select(AgentMessage).where(AgentMessage.execution_id == ex.id).order_by(AgentMessage.id))
    ]
    row["approvals"] = [
        {"subject": a.subject, "decision": a.decision, "comment": a.comment, "created_at": a.created_at, "user": name}
        for a, name in db.execute(select(ApprovalRecord, User.full_name).join(User, User.id == ApprovalRecord.user_id)
                                  .where(ApprovalRecord.agent_execution_id == ex.id).order_by(ApprovalRecord.id))
    ]
    if wo:
        tech = db.get(Technician, wo.technician_id) if wo.technician_id else None
        row["work_order"] |= {
            "priority": wo.priority, "root_cause": wo.root_cause, "description": wo.description, "repair_steps": wo.repair_steps,
            "required_parts": wo.required_parts, "safety_precautions": wo.safety_precautions, "citations": wo.citations,
            "estimated_hours": wo.estimated_hours, "scheduled_for": wo.scheduled_for, "failure_category": wo.failure_category,
            "technician": {"id": tech.id, "name": tech.full_name} if tech else None,
        }
    row["technicians"] = [{"id": t.id, "name": t.full_name, "specialty": t.specialty, "shift": t.shift, "available": t.is_available}
                          for t in db.scalars(select(Technician).where(Technician.organization_id == user.organization_id).order_by(Technician.full_name))]
    return row


class StartBody(BaseModel):
    machine_code: str = Field(min_length=2, max_length=20)


class ReviewBody(BaseModel):
    decision: Literal["approve", "reject", "revise"]
    comment: str | None = Field(default=None, max_length=1000)
    edits: dict[str, Any] | None = None


@agents_router.post("/executions", status_code=202)
def start_execution(body: StartBody, user: Operator, db: DbSession, agents: Agents) -> dict:
    machine = machine_repo.get_machine_by_code(db, user.organization_id, body.machine_code)
    if machine is None:
        raise NotFoundError(f"Machine '{body.machine_code}' was not found")
    execution_id, _ = agents.start(user.organization_id, machine.id, trigger="manual", user_id=user.id)
    _audit(db, user, "agent.start", "agent_execution", execution_id, {"machine": machine.code})
    return {"execution_id": execution_id}


@agents_router.post("/executions/{execution_id}/review", status_code=202)
def review_execution(execution_id: int, body: ReviewBody, user: Reviewer, db: DbSession, agents: Agents) -> dict:
    if body.decision == "revise" and not (body.comment or "").strip():
        raise ConflictError("Say what to look at again when requesting another diagnosis")
    edits = body.edits or {}
    if "scheduled_for" in edits and edits["scheduled_for"]:
        try:
            datetime.fromisoformat(str(edits["scheduled_for"]))
        except ValueError as error:
            raise ConflictError("scheduled_for must be an ISO date and time") from error
    agents.review(execution_id, user.organization_id, user, body.decision, body.comment, edits)
    _audit(db, user, f"agent.review.{body.decision}", "agent_execution", execution_id, {"edited": sorted(edits)})
    return {"execution_id": execution_id, "decision": body.decision}


# =====================================================================================
# Copilot
# =====================================================================================

class ChatBody(BaseModel):
    message: str = Field(min_length=2, max_length=2000)
    conversation_id: str | None = Field(default=None, max_length=36)


@copilot_router.post("/chat")
def chat(body: ChatBody, user: CurrentUser, agents: Agents,
         index: Annotated[KnowledgeIndex, Depends(get_index)],
         session_factory: Annotated[Any, Depends(get_session_factory)]) -> StreamingResponse:
    """Server-sent events: meta, delta (text), action, citations, done."""
    user_id = user.id

    def start_investigation(machine_id: int) -> int:
        return agents.start(user.organization_id, machine_id, trigger="copilot", user_id=user_id)[0]

    def events() -> Iterator[str]:
        with session_factory() as db:
            current = db.get(User, user_id)
            try:
                for event in copilot_service.answer(db, index, agents.provider, current, body.message,
                                                    body.conversation_id, start_investigation):
                    yield f"data: {json.dumps(event, default=str)}\n\n"
            except Exception as error:  # noqa: BLE001 - report inside the stream; headers are already sent
                yield f"data: {json.dumps({'type': 'error', 'message': str(error)})}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@copilot_router.get("/conversations")
def list_conversations(user: CurrentUser, db: DbSession) -> list[dict]:
    return copilot_service.conversations(db, user)


@copilot_router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str, user: CurrentUser, db: DbSession) -> list[dict]:
    rows = db.scalars(select(CopilotMessage).where(CopilotMessage.conversation_id == conversation_id, CopilotMessage.user_id == user.id)
                      .order_by(CopilotMessage.id))
    return [{"id": m.id, "role": m.role, "content": m.content, "citations": m.citations, "llm_mode": m.llm_mode,
             "created_at": m.created_at} for m in rows]


# =====================================================================================
# Settings
# =====================================================================================

class SettingBody(BaseModel):
    value: Any


@settings_router.get("")
def list_settings(user: CurrentUser, db: DbSession) -> list[dict]:
    return settings_service.all_settings(db, user.organization_id)


@settings_router.put("/{key}")
def update_setting(key: str, body: SettingBody, user: Admin, db: DbSession) -> dict:
    value = settings_service.set_setting(db, user.organization_id, key, body.value, user.id)
    _audit(db, user, "settings.update", "setting", key, {"value": value})
    return {"key": key, "value": value}
