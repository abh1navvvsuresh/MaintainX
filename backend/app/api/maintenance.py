"""Maintenance operations: work orders, technicians, spare parts, components, calendar,
repair history, analytics and exports, plus user administration and the audit log."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select

from app.api.deps import CurrentUser, DbSession, require_roles
from app.core.errors import ConflictError, NotFoundError
from app.core.security import Role, hash_password
from app.database.session import utcnow
from app.models import (
    AgentExecution,
    ApprovalRecord,
    AuditLog,
    Machine,
    MaintenanceRecord,
    SparePart,
    Technician,
    User,
    WorkOrder,
)
from app.rag.index import KnowledgeIndex, get_index
from app.repositories import machines as machine_repo
from app.services import analytics as analytics_service
from app.services import work_orders as wo_service
from app.services.machines import equipment_label

work_orders_router = APIRouter(prefix="/work-orders", tags=["work orders"])
maintenance_router = APIRouter(prefix="/maintenance", tags=["maintenance"])
analytics_router = APIRouter(prefix="/analytics", tags=["analytics"])
admin_router = APIRouter(tags=["administration"])

Operator = Annotated[User, Depends(require_roles(Role.ADMIN, Role.OPS_MANAGER, Role.ENGINEER))]
Reviewer = Annotated[User, Depends(require_roles(Role.ADMIN, Role.ENGINEER))]
FieldStaff = Annotated[User, Depends(require_roles(Role.ADMIN, Role.OPS_MANAGER, Role.ENGINEER, Role.TECHNICIAN))]
Manager = Annotated[User, Depends(require_roles(Role.ADMIN, Role.OPS_MANAGER))]
Admin = Annotated[User, Depends(require_roles(Role.ADMIN))]
Index = Annotated[KnowledgeIndex, Depends(get_index)]


def _audit(db, user: User, action: str, entity_type: str, entity_id: Any, details: dict | None = None) -> None:  # type: ignore[no-untyped-def]
    db.add(AuditLog(organization_id=user.organization_id, user_id=user.id, action=action, entity_type=entity_type,
                    entity_id=str(entity_id), details=details))


# =====================================================================================
# Work orders
# =====================================================================================

def _wo_row(wo: WorkOrder, machine: Machine, tech: Technician | None) -> dict:
    steps = wo.repair_steps or []
    done = sum(1 for x in (wo.checklist_state or []) if x)
    return {
        "id": wo.id, "code": wo.code, "origin": wo.origin, "priority": wo.priority, "failure_category": wo.failure_category,
        "description": wo.description, "root_cause": wo.root_cause, "approval_status": wo.approval_status,
        "completion_status": wo.completion_status, "scheduled_for": wo.scheduled_for, "estimated_hours": wo.estimated_hours,
        "created_at": wo.created_at, "started_at": wo.started_at, "completed_at": wo.completed_at,
        "machine": {"code": machine.code, "name": machine.name, "equipment_label": equipment_label(machine.equipment_type),
                    "location": machine.location, "status": machine.status},
        "technician": {"id": tech.id, "name": tech.full_name} if tech else None,
        "progress": {"done": done, "total": len(steps)}, "alert_id": wo.alert_id, "agent_execution_id": wo.agent_execution_id,
    }


def _rows(db, wos: list[WorkOrder]) -> list[dict]:  # type: ignore[no-untyped-def]
    machines = {m.id: m for m in db.scalars(select(Machine).where(Machine.id.in_({w.machine_id for w in wos})))}
    techs = {t.id: t for t in db.scalars(select(Technician).where(Technician.id.in_({w.technician_id for w in wos if w.technician_id})))}
    return [_wo_row(w, machines[w.machine_id], techs.get(w.technician_id)) for w in wos]


@work_orders_router.get("")
def list_work_orders(
    user: CurrentUser, db: DbSession,
    status: Annotated[Literal["all", "pending_approval", "scheduled", "in_progress", "completed", "closed"], Query()] = "all",
    machine: Annotated[str | None, Query(max_length=20)] = None,
    mine: bool = False,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> dict:
    stmt = select(WorkOrder).where(WorkOrder.organization_id == user.organization_id)
    if status == "pending_approval":
        stmt = stmt.where(WorkOrder.approval_status == "pending_approval")
    elif status == "scheduled":
        stmt = stmt.where(WorkOrder.approval_status == "approved", WorkOrder.completion_status == "not_started")
    elif status == "in_progress":
        stmt = stmt.where(WorkOrder.completion_status == "in_progress")
    elif status == "completed":
        stmt = stmt.where(WorkOrder.completion_status == "completed")
    elif status == "closed":
        stmt = stmt.where(WorkOrder.completion_status.in_(("completed", "cancelled")))
    if machine:
        stmt = stmt.join(Machine, Machine.id == WorkOrder.machine_id).where(func.lower(Machine.code) == machine.lower())
    if mine:
        tech_id = db.scalar(select(Technician.id).where(Technician.user_id == user.id))
        stmt = stmt.where(WorkOrder.technician_id == tech_id)
    wos = list(db.scalars(stmt.order_by(WorkOrder.id.desc()).limit(limit)))
    counts = {
        "pending_approval": db.scalar(select(func.count()).select_from(WorkOrder).where(WorkOrder.organization_id == user.organization_id, WorkOrder.approval_status == "pending_approval")),
        "scheduled": db.scalar(select(func.count()).select_from(WorkOrder).where(WorkOrder.organization_id == user.organization_id, WorkOrder.approval_status == "approved", WorkOrder.completion_status == "not_started")),
        "in_progress": db.scalar(select(func.count()).select_from(WorkOrder).where(WorkOrder.organization_id == user.organization_id, WorkOrder.completion_status == "in_progress")),
    }
    return {"items": _rows(db, wos), "counts": counts}


@work_orders_router.get("/{work_order_id}")
def get_work_order(work_order_id: int, user: CurrentUser, db: DbSession) -> dict:
    wo = wo_service.owned(db, user, work_order_id)
    row = _rows(db, [wo])[0]
    execution = db.get(AgentExecution, wo.agent_execution_id) if wo.agent_execution_id else None
    record = db.scalar(select(MaintenanceRecord).where(MaintenanceRecord.work_order_id == wo.id))
    tech_user_id = db.scalar(select(Technician.user_id).where(Technician.id == wo.technician_id)) if wo.technician_id else None
    row |= {
        "repair_steps": wo.repair_steps or [], "checklist_state": wo.checklist_state or [], "required_parts": wo.required_parts or [],
        "safety_precautions": wo.safety_precautions or [], "citations": wo.citations or [], "diagnosis_feedback": wo.diagnosis_feedback,
        "approved_at": wo.approved_at, "assigned_to_me": tech_user_id == user.id,
        "investigation": {"id": execution.id, "status": execution.status, "confidence": execution.confidence,
                          "low_confidence": ((execution.diagnosis or {}).get("critique") or {}).get("low_confidence", False)} if execution else None,
        "record": {"performed_at": record.performed_at, "observations": record.observations, "replaced_components": record.replaced_components,
                   "downtime_hours": record.downtime_hours, "cost": record.cost, "outcome": record.outcome} if record else None,
        "history": [
            {"subject": a.subject, "decision": a.decision, "comment": a.comment, "user": name, "at": a.created_at}
            for a, name in db.execute(select(ApprovalRecord, User.full_name).join(User, User.id == ApprovalRecord.user_id)
                                      .where(ApprovalRecord.work_order_id == wo.id).order_by(ApprovalRecord.id))
        ],
        "technicians": [{"id": t.id, "name": t.full_name, "specialty": t.specialty, "shift": t.shift, "available": t.is_available}
                        for t in db.scalars(select(Technician).where(Technician.organization_id == user.organization_id).order_by(Technician.full_name))],
    }
    return row


class WorkOrderBody(BaseModel):
    priority: Literal["low", "medium", "high", "urgent"] = "medium"
    description: str = Field(min_length=3, max_length=4000)
    root_cause: str | None = Field(default=None, max_length=2000)
    failure_category: str | None = Field(default=None, max_length=60)
    repair_steps: list[str] = Field(default_factory=list, max_length=50)
    required_parts: list[dict] = Field(default_factory=list, max_length=30)
    safety_precautions: list[str] = Field(default_factory=list, max_length=30)
    estimated_hours: float | None = Field(default=None, ge=0, le=500)
    technician_id: int | None = None
    scheduled_for: datetime | None = None


class CreateWorkOrder(WorkOrderBody):
    machine_code: str = Field(min_length=2, max_length=20)


class UpdateWorkOrder(BaseModel):
    priority: Literal["low", "medium", "high", "urgent"] | None = None
    description: str | None = Field(default=None, min_length=3, max_length=4000)
    root_cause: str | None = Field(default=None, max_length=2000)
    repair_steps: list[str] | None = Field(default=None, max_length=50)
    safety_precautions: list[str] | None = Field(default=None, max_length=30)
    estimated_hours: float | None = Field(default=None, ge=0, le=500)
    technician_id: int | None = None
    scheduled_for: datetime | None = None


class DecisionBody(BaseModel):
    comment: str | None = Field(default=None, max_length=1000)


class StepBody(BaseModel):
    index: int = Field(ge=0)
    done: bool


class PartUse(BaseModel):
    part_number: str = Field(max_length=80)
    quantity: int = Field(ge=1, le=100)


class CompleteBody(BaseModel):
    outcome: Literal["resolved", "partial", "not_resolved"]
    observations: str | None = Field(default=None, max_length=4000)
    replaced_components: list[str] = Field(default_factory=list, max_length=20)
    parts_used: list[PartUse] = Field(default_factory=list, max_length=30)
    downtime_hours: float = Field(ge=0, le=1000)
    cost: float | None = Field(default=None, ge=0)
    diagnosis_feedback: Literal["correct", "partly", "incorrect"] | None = None
    component_category: str | None = Field(default=None, max_length=60)


@work_orders_router.post("", status_code=201)
def create_work_order(body: CreateWorkOrder, user: Operator, db: DbSession) -> dict:
    machine = machine_repo.get_machine_by_code(db, user.organization_id, body.machine_code)
    if machine is None:
        raise NotFoundError(f"Machine '{body.machine_code}' was not found")
    wo = wo_service.create(db, user, machine, body.model_dump(exclude={"machine_code"}))
    _audit(db, user, "work_order.create", "work_order", wo.code)
    return _rows(db, [wo])[0]


@work_orders_router.patch("/{work_order_id}")
def update_work_order(work_order_id: int, body: UpdateWorkOrder, user: Operator, db: DbSession) -> dict:
    wo = wo_service.update(db, user, wo_service.owned(db, user, work_order_id), body.model_dump(exclude_unset=True))
    _audit(db, user, "work_order.update", "work_order", wo.code, {"fields": sorted(body.model_dump(exclude_unset=True))})
    return _rows(db, [wo])[0]


@work_orders_router.post("/{work_order_id}/approve")
def approve_work_order(work_order_id: int, body: DecisionBody, user: Reviewer, db: DbSession) -> dict:
    wo = wo_service.decide(db, user, wo_service.owned(db, user, work_order_id), True, body.comment)
    _audit(db, user, "work_order.approve", "work_order", wo.code)
    return _rows(db, [wo])[0]


@work_orders_router.post("/{work_order_id}/reject")
def reject_work_order(work_order_id: int, body: DecisionBody, user: Reviewer, db: DbSession) -> dict:
    wo = wo_service.decide(db, user, wo_service.owned(db, user, work_order_id), False, body.comment)
    _audit(db, user, "work_order.reject", "work_order", wo.code)
    return _rows(db, [wo])[0]


@work_orders_router.post("/{work_order_id}/start")
def start_work_order(work_order_id: int, user: FieldStaff, db: DbSession) -> dict:
    wo = wo_service.start(db, user, wo_service.owned(db, user, work_order_id))
    _audit(db, user, "work_order.start", "work_order", wo.code)
    return _rows(db, [wo])[0]


@work_orders_router.put("/{work_order_id}/checklist")
def check_step(work_order_id: int, body: StepBody, user: FieldStaff, db: DbSession) -> dict:
    wo = wo_service.check_step(db, user, wo_service.owned(db, user, work_order_id), body.index, body.done)
    return {"checklist_state": wo.checklist_state}


@work_orders_router.post("/{work_order_id}/complete")
def complete_work_order(work_order_id: int, body: CompleteBody, request: Request, user: FieldStaff, db: DbSession, index: Index) -> dict:
    wo = wo_service.owned(db, user, work_order_id)
    data = body.model_dump()
    data["parts_used"] = [p.model_dump() for p in body.parts_used]
    record = wo_service.complete(db, user, wo, data, runtime=getattr(request.app.state, "telemetry", None), index=index)
    _audit(db, user, "work_order.complete", "work_order", wo.code, {"outcome": body.outcome, "feedback": body.diagnosis_feedback})
    return {**_rows(db, [wo])[0], "maintenance_record_id": record.id}


@work_orders_router.post("/{work_order_id}/cancel")
def cancel_work_order(work_order_id: int, body: DecisionBody, user: Operator, db: DbSession) -> dict:
    wo = wo_service.cancel(db, user, wo_service.owned(db, user, work_order_id), body.comment)
    _audit(db, user, "work_order.cancel", "work_order", wo.code)
    return _rows(db, [wo])[0]


# =====================================================================================
# Technicians, parts, components, machines, calendar, records
# =====================================================================================

class TechnicianBody(BaseModel):
    full_name: str = Field(min_length=2, max_length=160)
    specialty: str = Field(min_length=2, max_length=80)
    shift: Literal["day", "night"] = "day"
    facility_id: int | None = None
    is_available: bool = True


class TechnicianUpdate(BaseModel):
    specialty: str | None = Field(default=None, min_length=2, max_length=80)
    shift: Literal["day", "night"] | None = None
    is_available: bool | None = None
    facility_id: int | None = None


@maintenance_router.get("/technicians")
def list_technicians(user: CurrentUser, db: DbSession) -> list[dict]:
    since = utcnow() - timedelta(days=30)
    open_counts = dict(db.execute(select(WorkOrder.technician_id, func.count()).where(
        WorkOrder.organization_id == user.organization_id, WorkOrder.completion_status.in_(("not_started", "in_progress")),
        WorkOrder.approval_status == "approved").group_by(WorkOrder.technician_id)).all())
    done = dict(db.execute(select(MaintenanceRecord.technician_id, func.count()).where(MaintenanceRecord.performed_at >= since)
                           .group_by(MaintenanceRecord.technician_id)).all())
    hours = dict(db.execute(select(WorkOrder.technician_id, func.sum(WorkOrder.estimated_hours)).where(
        WorkOrder.organization_id == user.organization_id, WorkOrder.completion_status.in_(("not_started", "in_progress")),
        WorkOrder.approval_status == "approved").group_by(WorkOrder.technician_id)).all())
    from app.models import Facility

    facilities = dict(db.execute(select(Facility.id, Facility.name)).all())
    return [{"id": t.id, "full_name": t.full_name, "specialty": t.specialty, "shift": t.shift, "is_available": t.is_available,
             "facility_id": t.facility_id, "facility": facilities.get(t.facility_id), "has_login": t.user_id is not None,
             "open_work_orders": open_counts.get(t.id, 0), "scheduled_hours": round(hours.get(t.id) or 0, 1),
             "completed_30d": done.get(t.id, 0)}
            for t in db.scalars(select(Technician).where(Technician.organization_id == user.organization_id).order_by(Technician.full_name))]


@maintenance_router.post("/technicians", status_code=201)
def create_technician(body: TechnicianBody, user: Manager, db: DbSession) -> dict:
    tech = Technician(organization_id=user.organization_id, **body.model_dump())
    db.add(tech)
    db.flush()
    _audit(db, user, "technician.create", "technician", tech.id)
    return {"id": tech.id}


@maintenance_router.patch("/technicians/{technician_id}")
def update_technician(technician_id: int, body: TechnicianUpdate, user: Manager, db: DbSession) -> dict:
    tech = db.get(Technician, technician_id)
    if tech is None or tech.organization_id != user.organization_id:
        raise NotFoundError("Technician was not found")
    for field, value in body.model_dump(exclude_unset=True).items():
        setattr(tech, field, value)
    _audit(db, user, "technician.update", "technician", tech.id, body.model_dump(exclude_unset=True))
    return {"id": tech.id}


class PartBody(BaseModel):
    part_number: str = Field(min_length=2, max_length=80, pattern=r"^[A-Za-z0-9][A-Za-z0-9\-_.]*$")
    name: str = Field(min_length=2, max_length=160)
    category: str = Field(min_length=2, max_length=60)
    quantity_on_hand: int = Field(default=0, ge=0)
    reorder_level: int = Field(default=0, ge=0)
    unit_cost: float | None = Field(default=None, ge=0)
    lead_time_days: int | None = Field(default=None, ge=0, le=365)


class StockAdjust(BaseModel):
    delta: int = Field(ge=-10_000, le=10_000)
    reason: str = Field(min_length=2, max_length=200)


@maintenance_router.get("/parts")
def list_parts(user: CurrentUser, db: DbSession) -> list[dict]:
    reserved: dict[str, int] = {}
    for parts in db.scalars(select(WorkOrder.required_parts).where(
            WorkOrder.organization_id == user.organization_id, WorkOrder.approval_status.in_(("approved", "pending_approval")),
            WorkOrder.completion_status.in_(("not_started", "in_progress")))):
        for part in parts or []:
            reserved[part["part_number"]] = reserved.get(part["part_number"], 0) + int(part.get("quantity", 1))
    return [{"id": p.id, "part_number": p.part_number, "name": p.name, "category": p.category,
             "compatible": [equipment_label(t) for t in (p.compatible_equipment_types or [])],
             "quantity_on_hand": p.quantity_on_hand, "reorder_level": p.reorder_level, "unit_cost": p.unit_cost,
             "lead_time_days": p.lead_time_days, "reserved": reserved.get(p.part_number, 0),
             "low_stock": p.quantity_on_hand <= p.reorder_level}
            for p in db.scalars(select(SparePart).where(SparePart.organization_id == user.organization_id).order_by(SparePart.part_number))]


@maintenance_router.post("/parts", status_code=201)
def create_part(body: PartBody, user: Manager, db: DbSession) -> dict:
    if db.scalar(select(SparePart).where(SparePart.organization_id == user.organization_id, SparePart.part_number == body.part_number)):
        raise ConflictError(f"Part {body.part_number} already exists")
    part = SparePart(organization_id=user.organization_id, **body.model_dump())
    db.add(part)
    db.flush()
    _audit(db, user, "part.create", "spare_part", part.part_number)
    return {"id": part.id}


@maintenance_router.post("/parts/{part_id}/adjust")
def adjust_stock(part_id: int, body: StockAdjust, user: Manager, db: DbSession) -> dict:
    part = db.get(SparePart, part_id)
    if part is None or part.organization_id != user.organization_id:
        raise NotFoundError("Part was not found")
    if part.quantity_on_hand + body.delta < 0:
        raise ConflictError(f"Stock cannot go below zero (on hand: {part.quantity_on_hand})")
    part.quantity_on_hand += body.delta
    _audit(db, user, "part.adjust", "spare_part", part.part_number, body.model_dump())
    return {"id": part.id, "quantity_on_hand": part.quantity_on_hand}


@maintenance_router.get("/components")
def list_components(user: CurrentUser, db: DbSession) -> list[dict]:
    return analytics_service.components_overview(db, user.organization_id)


class MachineUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    location: str | None = Field(default=None, min_length=1, max_length=160)
    criticality: Literal["low", "medium", "high"] | None = None
    status: Literal["running", "idle", "maintenance", "offline"] | None = None
    maintenance_interval_days: int | None = Field(default=None, ge=1, le=3650)
    facility_id: int | None = None


@maintenance_router.patch("/machines/{code}")
def update_machine(code: str, body: MachineUpdate, user: Manager, db: DbSession) -> dict:
    machine = machine_repo.get_machine_by_code(db, user.organization_id, code)
    if machine is None:
        raise NotFoundError(f"Machine '{code}' was not found")
    changes = body.model_dump(exclude_unset=True)
    if "facility_id" in changes:
        from app.models import Facility

        facility = db.get(Facility, changes["facility_id"])
        if facility is None or facility.organization_id != user.organization_id:
            raise NotFoundError("Facility was not found")
    for field, value in changes.items():
        setattr(machine, field, value)
    _audit(db, user, "machine.update", "machine", machine.code, changes)
    return {"code": machine.code, **changes}


@maintenance_router.get("/calendar")
def get_calendar(user: CurrentUser, db: DbSession, start: date, end: date) -> list[dict]:
    if (end - start).days > 120 or end <= start:
        raise ConflictError("Choose a range of 1 to 120 days")
    as_dt = lambda d: datetime(d.year, d.month, d.day, tzinfo=utcnow().tzinfo)  # noqa: E731
    return analytics_service.calendar(db, user.organization_id, as_dt(start), as_dt(end))


@maintenance_router.get("/records")
def list_records(
    user: CurrentUser, db: DbSession,
    machine: Annotated[str | None, Query(max_length=20)] = None,
    kind: Annotated[str | None, Query(max_length=20)] = None,
    days: Annotated[int, Query(ge=1, le=3650)] = 365,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> dict:
    stmt = (select(MaintenanceRecord, Machine).join(Machine, Machine.id == MaintenanceRecord.machine_id)
            .where(Machine.organization_id == user.organization_id, MaintenanceRecord.performed_at >= utcnow() - timedelta(days=days)))
    if machine:
        stmt = stmt.where(func.lower(Machine.code) == machine.lower())
    if kind:
        stmt = stmt.where(MaintenanceRecord.kind == kind)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    techs = dict(db.execute(select(Technician.id, Technician.full_name)).all())
    wos = dict(db.execute(select(WorkOrder.id, WorkOrder.code)).all())
    rows = db.execute(stmt.order_by(MaintenanceRecord.performed_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    return {"total": total, "page": page, "page_size": page_size, "items": [
        {"id": r.id, "performed_at": r.performed_at, "machine_code": m.code, "machine_name": m.name, "kind": r.kind,
         "component_category": r.component_category, "summary": r.summary, "observations": r.observations,
         "replaced_components": r.replaced_components, "downtime_hours": r.downtime_hours, "cost": r.cost, "outcome": r.outcome,
         "technician": techs.get(r.technician_id), "work_order_code": wos.get(r.work_order_id),
         "work_order_id": r.work_order_id, "source": r.source}
        for r, m in rows]}


# =====================================================================================
# Analytics
# =====================================================================================

@analytics_router.get("/summary")
def analytics_summary(user: CurrentUser, db: DbSession, days: Annotated[int, Query(ge=7, le=730)] = 365) -> dict:
    return analytics_service.summary(db, user.organization_id, days)


@analytics_router.get("/export/{dataset}.csv")
def export(dataset: str, user: CurrentUser, db: DbSession, days: Annotated[int, Query(ge=1, le=3650)] = 365) -> Response:
    if dataset not in analytics_service.EXPORTS:
        raise NotFoundError(f"Unknown export '{dataset}'")
    body = analytics_service.export_csv(db, user.organization_id, dataset, days)
    _audit(db, user, "export.csv", "dataset", dataset, {"days": days})
    filename = f"maintainx_{dataset}_{utcnow():%Y%m%d}.csv"
    return Response(body, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# =====================================================================================
# Users and audit log
# =====================================================================================

class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=160)
    role: Role
    password: str = Field(min_length=12, max_length=200)


class UserUpdate(BaseModel):
    role: Role | None = None
    is_active: bool | None = None
    full_name: str | None = Field(default=None, min_length=2, max_length=160)


@admin_router.post("/users", status_code=201)
def create_user(body: UserCreate, user: Admin, db: DbSession) -> dict:
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise ConflictError("A user with this email already exists")
    created = User(organization_id=user.organization_id, email=email, full_name=body.full_name, role=body.role.value,
                   password_hash=hash_password(body.password))
    db.add(created)
    db.flush()
    _audit(db, user, "user.create", "user", created.id, {"email": email, "role": body.role.value})
    return {"id": created.id}


@admin_router.patch("/users/{user_id}")
def update_user(user_id: int, body: UserUpdate, user: Admin, db: DbSession) -> dict:
    target = db.get(User, user_id)
    if target is None or target.organization_id != user.organization_id:
        raise NotFoundError("User was not found")
    changes = body.model_dump(exclude_unset=True)
    if target.id == user.id and (changes.get("is_active") is False or ("role" in changes and changes["role"] != Role.ADMIN)):
        raise ConflictError("You cannot deactivate yourself or remove your own administrator role")
    for field, value in changes.items():
        setattr(target, field, value.value if isinstance(value, Role) else value)
    _audit(db, user, "user.update", "user", target.id, {k: (v.value if isinstance(v, Role) else v) for k, v in changes.items()})
    return {"id": target.id}


@admin_router.get("/audit-log")
def audit_log(
    user: Admin, db: DbSession,
    action: Annotated[str | None, Query(max_length=80)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> list[dict]:
    stmt = select(AuditLog, User.full_name).outerjoin(User, User.id == AuditLog.user_id).where(
        (AuditLog.organization_id == user.organization_id) | (AuditLog.organization_id.is_(None)))
    if action:
        stmt = stmt.where(AuditLog.action.like(f"{action}%"))
    return [{"id": a.id, "at": a.created_at, "user": name, "action": a.action, "entity_type": a.entity_type,
             "entity_id": a.entity_id, "details": a.details, "ip_address": a.ip_address}
            for a, name in db.execute(stmt.order_by(AuditLog.id.desc()).limit(limit))]
