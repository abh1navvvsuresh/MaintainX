from datetime import date, datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, EmailStr, Field

T = TypeVar("T")


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


# ---------- auth ----------

class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class UserOut(ORMModel):
    id: int
    email: str
    full_name: str
    role: str
    organization_id: int
    organization_name: str | None = None
    is_active: bool
    last_login_at: datetime | None = None


class LoginResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    user: UserOut


# ---------- assets ----------

class FacilityOut(ORMModel):
    id: int
    name: str
    code: str
    city: str | None
    country: str | None


class ComponentOut(ORMModel):
    id: int
    name: str
    category: str
    part_number: str | None
    installed_on: date | None
    expected_life_hours: int | None


class SensorSnapshot(BaseModel):
    ts: datetime
    temperature_c: float | None
    vibration_mm_s: float | None
    pressure_bar: float | None
    speed_rpm: float | None
    load_pct: float | None
    source: str


class PredictionSnapshot(BaseModel):
    """Latest model output for a machine. Absent until a trained model has scored it."""

    ts: datetime
    health_score: float | None
    failure_probability: float | None
    rul_hours: float | None
    model_name: str
    model_version: str


class MachineOut(BaseModel):
    id: int
    code: str
    name: str
    equipment_type: str
    equipment_label: str
    manufacturer: str
    model: str
    location: str
    facility: FacilityOut
    criticality: str
    status: str
    last_maintenance_at: datetime | None
    next_maintenance_due: date | None
    latest_reading: SensorSnapshot | None
    prediction: PredictionSnapshot | None


class MaintenanceRecordOut(ORMModel):
    id: int
    performed_at: datetime
    kind: str
    component_category: str | None
    summary: str
    downtime_hours: float | None
    cost: float | None
    outcome: str | None
    source: str


class MachineDetail(MachineOut):
    serial_number: str | None
    installed_on: date | None
    maintenance_interval_days: int
    components: list[ComponentOut]
    maintenance_history: list[MaintenanceRecordOut]


MachineStatus = Literal["running", "idle", "maintenance", "offline"]
Criticality = Literal["low", "medium", "high"]


class MachineCreate(BaseModel):
    code: str = Field(min_length=2, max_length=20, pattern=r"^[A-Za-z0-9][A-Za-z0-9\-]*$")
    name: str = Field(min_length=2, max_length=160)
    equipment_type: str
    manufacturer: str = Field(min_length=1, max_length=120)
    model: str = Field(min_length=1, max_length=120)
    location: str = Field(min_length=1, max_length=160)
    facility_id: int
    criticality: Criticality = "medium"
    status: MachineStatus = "idle"
    serial_number: str | None = Field(default=None, max_length=80)
    maintenance_interval_days: int = Field(default=90, ge=1, le=3650)


class TelemetrySeries(BaseModel):
    machine_code: str
    source_labels: list[str]
    points: list[SensorSnapshot]


# ---------- dashboard ----------

class CountItem(BaseModel):
    key: str
    label: str
    count: int


class UpcomingMaintenance(BaseModel):
    machine_code: str
    machine_name: str
    equipment_label: str
    facility_code: str
    due: date
    days_until: int


class RecentMaintenance(BaseModel):
    machine_code: str
    machine_name: str
    performed_at: datetime
    kind: str
    summary: str
    downtime_hours: float | None


class PredictionOverview(BaseModel):
    """Fleet-level model outputs. All None while models_available is False."""

    models_available: bool
    average_health_score: float | None
    machines_scored: int
    predicted_failures_24h: int | None


class TelemetryOverview(BaseModel):
    readings_last_24h: int
    latest_reading_at: datetime | None
    sources: list[str]


class MaintenanceOverview(BaseModel):
    window_days: int
    records: int
    downtime_hours: float
    cost: float
    by_kind: list[CountItem]
    data_sources: list[str]


class DashboardSummary(BaseModel):
    generated_at: datetime
    total_machines: int
    by_status: list[CountItem]
    by_equipment_type: list[CountItem]
    by_facility: list[CountItem]
    by_criticality: list[CountItem]
    active_alerts: int
    pending_work_orders: int
    overdue_maintenance: int
    predictions: PredictionOverview
    telemetry: TelemetryOverview
    maintenance: MaintenanceOverview
    upcoming_maintenance: list[UpcomingMaintenance]
    recent_maintenance: list[RecentMaintenance]


class ActivityBucket(BaseModel):
    bucket: datetime
    readings: int
    avg_temperature_c: float | None
    avg_vibration_mm_s: float | None
    avg_load_pct: float | None


class TelemetryActivity(BaseModel):
    hours: int
    sources: list[str]
    buckets: list[ActivityBucket]
