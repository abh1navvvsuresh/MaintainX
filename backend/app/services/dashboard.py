"""Executive dashboard aggregates. Every number is computed from the database."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.session import utcnow
from app.models import (
    Alert,
    Facility,
    Machine,
    MaintenanceRecord,
    ModelVersion,
    Prediction,
    SensorReading,
    WorkOrder,
)
from app.schemas.common import (
    ActivityBucket,
    CountItem,
    DashboardSummary,
    MaintenanceOverview,
    PredictionOverview,
    RecentMaintenance,
    TelemetryActivity,
    TelemetryOverview,
    UpcomingMaintenance,
)
from app.services.machines import equipment_label

STATUS_LABELS = {
    "running": "Running",
    "idle": "Idle",
    "maintenance": "Under maintenance",
    "offline": "Offline",
}


def _title(value: str) -> str:
    return value.replace("_", " ").capitalize()


def _counts(db: Session, org_id: int, column, labeller) -> list[CountItem]:  # type: ignore[no-untyped-def]
    rows = db.execute(
        select(column, func.count())
        .where(Machine.organization_id == org_id)
        .group_by(column)
        .order_by(func.count().desc())
    ).all()
    return [CountItem(key=str(k), label=labeller(str(k)), count=n) for k, n in rows]


def _prediction_overview(db: Session, org_id: int) -> PredictionOverview:
    has_models = bool(db.scalar(select(func.count()).select_from(ModelVersion)))
    latest = (
        select(Prediction.machine_id, func.max(Prediction.ts).label("ts"))
        .join(Machine, Machine.id == Prediction.machine_id)
        .where(Machine.organization_id == org_id)
        .group_by(Prediction.machine_id)
        .subquery()
    )
    rows = db.execute(
        select(Prediction.health_score, Prediction.rul_hours).join(
            latest, (Prediction.machine_id == latest.c.machine_id) & (Prediction.ts == latest.c.ts)
        )
    ).all()
    if not has_models or not rows:
        return PredictionOverview(
            models_available=False,
            average_health_score=None,
            machines_scored=0,
            predicted_failures_24h=None,
        )
    scores = [h for h, _ in rows if h is not None]
    return PredictionOverview(
        models_available=True,
        average_health_score=round(sum(scores) / len(scores), 1) if scores else None,
        machines_scored=len(rows),
        predicted_failures_24h=sum(1 for _, rul in rows if rul is not None and rul <= 24),
    )


def build_summary(db: Session, org_id: int, window_days: int) -> DashboardSummary:
    now = utcnow()
    today = now.date()
    machine_ids = select(Machine.id).where(Machine.organization_id == org_id)

    total = db.scalar(select(func.count()).select_from(Machine).where(Machine.organization_id == org_id)) or 0

    facility_rows = db.execute(
        select(Facility.code, Facility.name, func.count(Machine.id))
        .join(Machine, Machine.facility_id == Facility.id)
        .where(Facility.organization_id == org_id)
        .group_by(Facility.id)
        .order_by(func.count(Machine.id).desc())
    ).all()

    active_alerts = db.scalar(
        select(func.count()).select_from(Alert).where(
            Alert.organization_id == org_id, Alert.status.in_(("open", "acknowledged"))
        )
    ) or 0
    pending_work_orders = db.scalar(
        select(func.count()).select_from(WorkOrder).where(
            WorkOrder.organization_id == org_id,
            WorkOrder.completion_status.in_(("not_started", "in_progress")),
        )
    ) or 0
    overdue = db.scalar(
        select(func.count()).select_from(Machine).where(
            Machine.organization_id == org_id, Machine.next_maintenance_due < today
        )
    ) or 0

    # Telemetry
    day_ago = now - timedelta(hours=24)
    readings_24h = db.scalar(
        select(func.count()).select_from(SensorReading).where(
            SensorReading.machine_id.in_(machine_ids), SensorReading.ts >= day_ago
        )
    ) or 0
    latest_ts = db.scalar(
        select(SensorReading.ts)
        .where(SensorReading.machine_id.in_(machine_ids))
        .order_by(SensorReading.ts.desc())
        .limit(1)
    )
    sources = db.scalars(
        select(SensorReading.source)
        .where(SensorReading.machine_id.in_(machine_ids), SensorReading.ts >= day_ago)
        .distinct()
    ).all()

    # Maintenance within the selected window
    since = now - timedelta(days=window_days)
    window = (MaintenanceRecord.machine_id.in_(machine_ids), MaintenanceRecord.performed_at >= since)
    records, downtime, cost = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(MaintenanceRecord.downtime_hours), 0.0),
            func.coalesce(func.sum(MaintenanceRecord.cost), 0.0),
        ).where(*window)
    ).one()
    kind_rows = db.execute(
        select(MaintenanceRecord.kind, func.count()).where(*window).group_by(MaintenanceRecord.kind)
    ).all()
    maintenance_sources = db.scalars(select(MaintenanceRecord.source).where(*window).distinct()).all()

    upcoming_rows = db.execute(
        select(Machine, Facility.code)
        .join(Facility, Facility.id == Machine.facility_id)
        .where(Machine.organization_id == org_id, Machine.next_maintenance_due.is_not(None))
        .order_by(Machine.next_maintenance_due)
        .limit(8)
    ).all()
    recent_rows = db.execute(
        select(MaintenanceRecord, Machine.code, Machine.name)
        .join(Machine, Machine.id == MaintenanceRecord.machine_id)
        .where(Machine.organization_id == org_id)
        .order_by(MaintenanceRecord.performed_at.desc())
        .limit(6)
    ).all()

    return DashboardSummary(
        generated_at=now,
        total_machines=total,
        by_status=_counts(db, org_id, Machine.status, lambda k: STATUS_LABELS.get(k, _title(k))),
        by_equipment_type=_counts(db, org_id, Machine.equipment_type, equipment_label),
        by_facility=[CountItem(key=c, label=n, count=k) for c, n, k in facility_rows],
        by_criticality=_counts(db, org_id, Machine.criticality, _title),
        active_alerts=active_alerts,
        pending_work_orders=pending_work_orders,
        overdue_maintenance=overdue,
        predictions=_prediction_overview(db, org_id),
        telemetry=TelemetryOverview(
            readings_last_24h=readings_24h, latest_reading_at=latest_ts, sources=sorted(sources)
        ),
        maintenance=MaintenanceOverview(
            window_days=window_days,
            records=records,
            downtime_hours=round(float(downtime), 1),
            cost=round(float(cost), 2),
            by_kind=[CountItem(key=k, label=_title(k), count=n) for k, n in kind_rows],
            data_sources=sorted(maintenance_sources),
        ),
        upcoming_maintenance=[
            UpcomingMaintenance(
                machine_code=m.code,
                machine_name=m.name,
                equipment_label=equipment_label(m.equipment_type),
                facility_code=facility_code,
                due=m.next_maintenance_due,
                days_until=(m.next_maintenance_due - today).days,
            )
            for m, facility_code in upcoming_rows
        ],
        recent_maintenance=[
            RecentMaintenance(
                machine_code=code,
                machine_name=name,
                performed_at=r.performed_at,
                kind=r.kind,
                summary=r.summary,
                downtime_hours=r.downtime_hours,
            )
            for r, code, name in recent_rows
        ],
    )


def _hour_bucket(db: Session):  # type: ignore[no-untyped-def]
    """Dialect-specific expression truncating sensor_readings.ts to the hour."""
    if db.get_bind().dialect.name == "sqlite":
        return func.strftime("%Y-%m-%dT%H:00:00", SensorReading.ts)
    return func.date_trunc("hour", SensorReading.ts)


def build_telemetry_activity(db: Session, org_id: int, hours: int) -> TelemetryActivity:
    since = utcnow() - timedelta(hours=hours)
    machine_ids = select(Machine.id).where(Machine.organization_id == org_id)
    bucket = _hour_bucket(db).label("bucket")
    rows = db.execute(
        select(
            bucket,
            func.count(),
            func.avg(SensorReading.temperature_c),
            func.avg(SensorReading.vibration_mm_s),
            func.avg(SensorReading.load_pct),
        )
        .where(SensorReading.machine_id.in_(machine_ids), SensorReading.ts >= since)
        .group_by(bucket)
        .order_by(bucket)
    ).all()
    sources = db.scalars(
        select(SensorReading.source)
        .where(SensorReading.machine_id.in_(machine_ids), SensorReading.ts >= since)
        .distinct()
    ).all()

    def _as_dt(value: object) -> datetime:
        dt = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)

    def _round(value: float | None, digits: int) -> float | None:
        return round(float(value), digits) if value is not None else None

    return TelemetryActivity(
        hours=hours,
        sources=sorted(sources),
        buckets=[
            ActivityBucket(
                bucket=_as_dt(b),
                readings=n,
                avg_temperature_c=_round(t, 1),
                avg_vibration_mm_s=_round(v, 2),
                avg_load_pct=_round(load, 1),
            )
            for b, n, t, v, load in rows
        ],
    )
