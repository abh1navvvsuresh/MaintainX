"""Database access for machines and their latest telemetry / prediction / maintenance."""

from datetime import datetime

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    Machine,
    MaintenanceRecord,
    ModelVersion,
    Prediction,
    SensorReading,
)

SORT_COLUMNS = {
    "code": Machine.code,
    "name": Machine.name,
    "equipment_type": Machine.equipment_type,
    "status": Machine.status,
    "criticality": Machine.criticality,
    "location": Machine.location,
    "next_maintenance_due": Machine.next_maintenance_due,
}


def _filtered(
    organization_id: int,
    *,
    search: str | None,
    equipment_type: str | None,
    status: str | None,
    facility_id: int | None,
    criticality: str | None,
    machine_ids: list[int] | None = None,
) -> Select[tuple[Machine]]:
    stmt = select(Machine).where(Machine.organization_id == organization_id)
    if machine_ids is not None:
        stmt = stmt.where(Machine.id.in_(machine_ids))
    if search:
        like = f"%{search.strip().lower()}%"
        stmt = stmt.where(
            or_(
                func.lower(Machine.code).like(like),
                func.lower(Machine.name).like(like),
                func.lower(Machine.manufacturer).like(like),
                func.lower(Machine.model).like(like),
                func.lower(Machine.location).like(like),
            )
        )
    if equipment_type:
        stmt = stmt.where(Machine.equipment_type == equipment_type)
    if status:
        stmt = stmt.where(Machine.status == status)
    if facility_id:
        stmt = stmt.where(Machine.facility_id == facility_id)
    if criticality:
        stmt = stmt.where(Machine.criticality == criticality)
    return stmt


def list_machines(
    db: Session,
    organization_id: int,
    *,
    search: str | None = None,
    equipment_type: str | None = None,
    status: str | None = None,
    facility_id: int | None = None,
    criticality: str | None = None,
    machine_ids: list[int] | None = None,
    sort: str = "code",
    descending: bool = False,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[Machine], int]:
    base = _filtered(
        organization_id,
        search=search,
        equipment_type=equipment_type,
        status=status,
        facility_id=facility_id,
        criticality=criticality,
        machine_ids=machine_ids,
    )
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    column = SORT_COLUMNS.get(sort, Machine.code)
    order = column.desc() if descending else column.asc()
    rows = db.scalars(
        base.options(selectinload(Machine.facility))
        .order_by(order, Machine.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return list(rows), total


def get_machine_by_code(db: Session, organization_id: int, code: str) -> Machine | None:
    return db.scalar(
        select(Machine)
        .where(Machine.organization_id == organization_id, func.lower(Machine.code) == code.lower())
        .options(selectinload(Machine.facility), selectinload(Machine.components))
    )


def latest_readings(db: Session, machine_ids: list[int]) -> dict[int, SensorReading]:
    if not machine_ids:
        return {}
    latest = (
        select(SensorReading.machine_id, func.max(SensorReading.ts).label("ts"))
        .where(SensorReading.machine_id.in_(machine_ids))
        .group_by(SensorReading.machine_id)
        .subquery()
    )
    rows = db.scalars(
        select(SensorReading).join(
            latest,
            (SensorReading.machine_id == latest.c.machine_id) & (SensorReading.ts == latest.c.ts),
        )
    ).all()
    return {r.machine_id: r for r in rows}


def latest_predictions(
    db: Session, machine_ids: list[int]
) -> dict[int, tuple[Prediction, ModelVersion]]:
    if not machine_ids:
        return {}
    latest = (
        select(Prediction.machine_id, func.max(Prediction.ts).label("ts"))
        .where(Prediction.machine_id.in_(machine_ids))
        .group_by(Prediction.machine_id)
        .subquery()
    )
    rows = db.execute(
        select(Prediction, ModelVersion)
        .join(latest, (Prediction.machine_id == latest.c.machine_id) & (Prediction.ts == latest.c.ts))
        .join(ModelVersion, ModelVersion.id == Prediction.model_version_id)
    ).all()
    return {p.machine_id: (p, mv) for p, mv in rows}


def last_maintenance(db: Session, machine_ids: list[int]) -> dict[int, datetime]:
    if not machine_ids:
        return {}
    rows = db.execute(
        select(MaintenanceRecord.machine_id, func.max(MaintenanceRecord.performed_at))
        .where(MaintenanceRecord.machine_id.in_(machine_ids))
        .group_by(MaintenanceRecord.machine_id)
    ).all()
    return {machine_id: ts for machine_id, ts in rows}
