"""Assemble machine API views from ORM rows."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError
from app.database.session import utcnow
from app.models import Facility, Machine, MaintenanceRecord, SensorReading
from app.repositories import machines as repo
from app.schemas.common import (
    ComponentOut,
    FacilityOut,
    MachineCreate,
    MachineDetail,
    MachineOut,
    MaintenanceRecordOut,
    PredictionSnapshot,
    SensorSnapshot,
    TelemetrySeries,
)
from app.telemetry.profiles import PROFILES, EquipmentType


def equipment_label(equipment_type: str) -> str:
    try:
        return PROFILES[EquipmentType(equipment_type)].label
    except ValueError:
        return equipment_type.replace("_", " ").title()


def _snapshot(reading: SensorReading) -> SensorSnapshot:
    return SensorSnapshot(
        ts=reading.ts,
        temperature_c=reading.temperature_c,
        vibration_mm_s=reading.vibration_mm_s,
        pressure_bar=reading.pressure_bar,
        speed_rpm=reading.speed_rpm,
        load_pct=reading.load_pct,
        source=reading.source,
    )


def build_machine_views(db: Session, machines: list[Machine]) -> list[MachineOut]:
    ids = [m.id for m in machines]
    readings = repo.latest_readings(db, ids)
    predictions = repo.latest_predictions(db, ids)
    maintenance = repo.last_maintenance(db, ids)
    views: list[MachineOut] = []
    for m in machines:
        prediction = None
        if m.id in predictions:
            p, mv = predictions[m.id]
            prediction = PredictionSnapshot(
                ts=p.ts,
                health_score=p.health_score,
                failure_probability=p.failure_probability,
                rul_hours=p.rul_hours,
                model_name=mv.name,
                model_version=mv.version,
            )
        views.append(
            MachineOut(
                id=m.id,
                code=m.code,
                name=m.name,
                equipment_type=m.equipment_type,
                equipment_label=equipment_label(m.equipment_type),
                manufacturer=m.manufacturer,
                model=m.model,
                location=m.location,
                facility=FacilityOut.model_validate(m.facility),
                criticality=m.criticality,
                status=m.status,
                last_maintenance_at=maintenance.get(m.id),
                next_maintenance_due=m.next_maintenance_due,
                latest_reading=_snapshot(readings[m.id]) if m.id in readings else None,
                prediction=prediction,
            )
        )
    return views


def get_machine_detail(db: Session, organization_id: int, code: str) -> MachineDetail:
    machine = repo.get_machine_by_code(db, organization_id, code)
    if machine is None:
        raise NotFoundError(f"Machine '{code}' was not found")
    base = build_machine_views(db, [machine])[0]
    history = db.scalars(
        select(MaintenanceRecord)
        .where(MaintenanceRecord.machine_id == machine.id)
        .order_by(MaintenanceRecord.performed_at.desc())
        .limit(25)
    ).all()
    return MachineDetail(
        **base.model_dump(),
        serial_number=machine.serial_number,
        installed_on=machine.installed_on,
        maintenance_interval_days=machine.maintenance_interval_days,
        components=[ComponentOut.model_validate(c) for c in machine.components],
        maintenance_history=[MaintenanceRecordOut.model_validate(r) for r in history],
    )


def create_machine(db: Session, organization_id: int, data: MachineCreate) -> Machine:
    if data.equipment_type not in {t.value for t in EquipmentType}:
        raise ConflictError(f"Unknown equipment type '{data.equipment_type}'")
    facility = db.get(Facility, data.facility_id)
    if facility is None or facility.organization_id != organization_id:
        raise NotFoundError("Facility was not found")
    if repo.get_machine_by_code(db, organization_id, data.code):
        raise ConflictError(f"A machine with ID '{data.code}' already exists")
    machine = Machine(organization_id=organization_id, **data.model_dump())
    machine.code = data.code.upper()
    db.add(machine)
    db.flush()
    return machine


def get_telemetry(db: Session, organization_id: int, code: str, hours: int) -> TelemetrySeries:
    machine = repo.get_machine_by_code(db, organization_id, code)
    if machine is None:
        raise NotFoundError(f"Machine '{code}' was not found")
    since = utcnow() - timedelta(hours=hours)
    rows = db.scalars(
        select(SensorReading)
        .where(SensorReading.machine_id == machine.id, SensorReading.ts >= since)
        .order_by(SensorReading.ts)
    ).all()
    return TelemetrySeries(
        machine_code=machine.code,
        source_labels=sorted({r.source for r in rows}),
        points=[_snapshot(r) for r in rows],
    )
