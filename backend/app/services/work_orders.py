"""Work order lifecycle: create, edit, approve, start, check off steps, complete.

Completing a work order closes the loop: a maintenance record is written, spare parts are
drawn from stock, the alert is resolved, the machine's next service date moves, the
simulated machine is restored if it was the one repaired, and the machine's repair history
document is re-indexed so the next diagnosis can retrieve this repair as a past incident.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, PermissionDeniedError
from app.core.security import Role
from app.database.session import utcnow
from app.models import (
    AgentExecution,
    Alert,
    ApprovalRecord,
    Document,
    Machine,
    MaintenanceRecord,
    SparePart,
    Technician,
    User,
    WorkOrder,
)

logger = logging.getLogger("maintainx.work_orders")
OPEN = ("not_started", "in_progress")
EDITABLE = {"priority", "description", "root_cause", "repair_steps", "required_parts", "safety_precautions",
            "estimated_hours", "technician_id", "scheduled_for", "failure_category"}


def owned(db: Session, user: User, work_order_id: int) -> WorkOrder:
    wo = db.get(WorkOrder, work_order_id)
    if wo is None or wo.organization_id != user.organization_id:
        raise NotFoundError("Work order was not found")
    return wo


def awaiting_review(db: Session, wo: WorkOrder) -> AgentExecution | None:
    if wo.agent_execution_id is None:
        return None
    execution = db.get(AgentExecution, wo.agent_execution_id)
    return execution if execution and execution.status in ("queued", "running", "awaiting_approval") else None


def _check_technician(db: Session, user: User, technician_id: int | None) -> None:
    if technician_id is not None:
        tech = db.get(Technician, technician_id)
        if tech is None or tech.organization_id != user.organization_id:
            raise NotFoundError("Technician was not found")


def create(db: Session, user: User, machine: Machine, data: dict) -> WorkOrder:
    _check_technician(db, user, data.get("technician_id"))
    steps = data.get("repair_steps") or []
    # Engineers and administrators approve their own manual work orders; others need review.
    approved = user.role in (Role.ADMIN.value, Role.ENGINEER.value)
    wo = WorkOrder(organization_id=user.organization_id, code="TMP", machine_id=machine.id, origin="manual",
                   approval_status="approved" if approved else "pending_approval", completion_status="not_started",
                   checklist_state=[False] * len(steps), approved_at=utcnow() if approved else None,
                   approved_by_user_id=user.id if approved else None, **data)
    db.add(wo)
    db.flush()
    wo.code = f"WO-{wo.id:06d}"
    return wo


def update(db: Session, user: User, wo: WorkOrder, changes: dict) -> WorkOrder:
    if wo.completion_status in ("completed", "cancelled"):
        raise ConflictError(f"{wo.code} is {wo.completion_status} and can no longer be edited")
    if awaiting_review(db, wo):
        raise ConflictError(f"{wo.code} is part of an investigation awaiting review; edit it there when approving")
    unknown = set(changes) - EDITABLE
    if unknown:
        raise ConflictError(f"These fields cannot be edited: {', '.join(sorted(unknown))}")
    _check_technician(db, user, changes.get("technician_id"))
    for field, value in changes.items():
        setattr(wo, field, value)
    if "repair_steps" in changes:
        wo.checklist_state = [False] * len(wo.repair_steps or [])
    return wo


def decide(db: Session, user: User, wo: WorkOrder, approve: bool, comment: str | None) -> WorkOrder:
    if wo.approval_status != "pending_approval":
        raise ConflictError(f"{wo.code} is {wo.approval_status.replace('_', ' ')}, not awaiting approval")
    if awaiting_review(db, wo):
        raise ConflictError(f"{wo.code} was drafted by an investigation; approve it from the investigation review")
    now = utcnow()
    if approve:
        wo.approval_status, wo.approved_at, wo.approved_by_user_id = "approved", now, user.id
    else:
        wo.approval_status, wo.completion_status = "rejected", "cancelled"
    db.add(ApprovalRecord(work_order_id=wo.id, user_id=user.id, subject="work_order",
                          decision="approved" if approve else "rejected", comment=comment))
    return wo


def _assigned_to(db: Session, user: User, wo: WorkOrder) -> bool:
    if user.role != Role.TECHNICIAN.value:
        return True
    tech = db.scalar(select(Technician).where(Technician.user_id == user.id))
    return tech is not None and tech.id == wo.technician_id


def start(db: Session, user: User, wo: WorkOrder) -> WorkOrder:
    if wo.approval_status != "approved":
        raise ConflictError(f"{wo.code} must be approved by an engineer before work starts")
    if wo.completion_status != "not_started":
        raise ConflictError(f"{wo.code} is already {wo.completion_status.replace('_', ' ')}")
    if not _assigned_to(db, user, wo):
        raise PermissionDeniedError("Only the assigned technician can start this work order")
    wo.completion_status, wo.started_at = "in_progress", utcnow()
    db.get(Machine, wo.machine_id).status = "maintenance"  # restored to running when the repair is resolved
    return wo


def check_step(db: Session, user: User, wo: WorkOrder, index: int, done: bool) -> WorkOrder:
    if wo.completion_status != "in_progress":
        raise ConflictError("Start the work order before checking off steps")
    if not _assigned_to(db, user, wo):
        raise PermissionDeniedError("Only the assigned technician can update this checklist")
    steps = wo.repair_steps or []
    if not 0 <= index < len(steps):
        raise NotFoundError("Step was not found")
    state = list(wo.checklist_state or [False] * len(steps))
    state += [False] * (len(steps) - len(state))
    state[index] = done
    wo.checklist_state = state
    return wo


def complete(db: Session, user: User, wo: WorkOrder, data: dict, runtime=None, index=None) -> MaintenanceRecord:  # type: ignore[no-untyped-def]
    if wo.completion_status != "in_progress":
        raise ConflictError("Only work in progress can be completed")
    if not _assigned_to(db, user, wo):
        raise PermissionDeniedError("Only the assigned technician can complete this work order")
    unchecked = [i + 1 for i, done in enumerate(wo.checklist_state or []) if not done]
    if unchecked and data["outcome"] == "resolved":
        raise ConflictError(f"Steps {', '.join(map(str, unchecked))} are not checked off")

    parts = {p.part_number: p for p in db.scalars(select(SparePart).where(
        SparePart.organization_id == wo.organization_id,
        SparePart.part_number.in_([u["part_number"] for u in data.get("parts_used", [])])))}
    for used in data.get("parts_used", []):
        part = parts.get(used["part_number"])
        if part is None:
            raise NotFoundError(f"Part {used['part_number']} is not in the inventory")
        if part.quantity_on_hand < used["quantity"]:
            raise ConflictError(f"Only {part.quantity_on_hand} of {part.part_number} in stock")
    cost = data.get("cost")
    if cost is None:
        cost = sum((parts[u["part_number"]].unit_cost or 0) * u["quantity"] for u in data.get("parts_used", []))
    for used in data.get("parts_used", []):
        parts[used["part_number"]].quantity_on_hand -= used["quantity"]

    now = utcnow()
    machine = db.get(Machine, wo.machine_id)
    technician_id = wo.technician_id or db.scalar(select(Technician.id).where(Technician.user_id == user.id))
    record = MaintenanceRecord(
        machine_id=machine.id, work_order_id=wo.id, technician_id=technician_id, performed_at=now,
        kind="corrective" if wo.alert_id or wo.origin == "ai" else "preventive",
        component_category=data.get("component_category") or wo.failure_category,
        summary=data.get("summary") or f"{wo.code}: {wo.root_cause or wo.description}"[:500],
        observations=data.get("observations"), replaced_components=data.get("replaced_components") or [],
        downtime_hours=data.get("downtime_hours"), cost=round(cost, 2) if cost else None, outcome=data["outcome"],
        source="work_order",
    )
    db.add(record)
    wo.completion_status, wo.completed_at = "completed", now
    wo.diagnosis_feedback = data.get("diagnosis_feedback")
    if wo.alert_id and data["outcome"] == "resolved":
        alert = db.get(Alert, wo.alert_id)
        if alert.status != "resolved":
            alert.status, alert.resolved_at, alert.resolution = "resolved", now, "repaired"
            alert.resolution_note = f"Closed by {wo.code}"
    if data["outcome"] == "resolved":
        machine.next_maintenance_due = (now + timedelta(days=machine.maintenance_interval_days)).date()
        if machine.status in ("maintenance", "offline"):
            machine.status = "running"
        if runtime is not None:
            runtime.repair(machine.code)
    db.flush()
    if index is not None:
        try:
            reindex_repair_history(db, index, machine)
        except Exception:  # noqa: BLE001 - the repair is recorded even if indexing fails
            logger.exception("Could not re-index repair history for %s", machine.code)
    return record


def reindex_repair_history(db: Session, index, machine: Machine) -> None:  # type: ignore[no-untyped-def]
    from app.services import knowledge as knowledge_service

    filename = f"repair_history_{machine.code}.md"
    old = db.scalar(select(Document).where(Document.organization_id == machine.organization_id, Document.filename == filename))
    if old is not None:
        index.remove(old.id)
        db.delete(old)
        db.flush()
    paths = {m.code: p for m, p in knowledge_service.write_repair_records(db, machine.organization_id)}
    if machine.code in paths:
        knowledge_service.ingest_path(db, index, machine.organization_id, paths[machine.code], doc_type="repair_record",
                                      origin="maintenance_records", equipment_type=machine.equipment_type,
                                      equipment_model=machine.model)


def cancel(db: Session, user: User, wo: WorkOrder, comment: str | None) -> WorkOrder:
    if wo.completion_status in ("completed", "cancelled"):
        raise ConflictError(f"{wo.code} is already {wo.completion_status}")
    if awaiting_review(db, wo):
        raise ConflictError(f"{wo.code} is awaiting review; reject it from the investigation instead")
    wo.completion_status = "cancelled"
    db.add(ApprovalRecord(work_order_id=wo.id, user_id=user.id, subject="work_order", decision="cancelled", comment=comment))
    machine = db.get(Machine, wo.machine_id)
    if machine.status == "maintenance":
        machine.status = "running"
    return wo
