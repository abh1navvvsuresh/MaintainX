"""Assets and their data: machines, components, telemetry, anomalies, predictions."""

from datetime import date, datetime

from sqlalchemy import JSON, Date, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base, TimestampMixin, UTCDateTime, utcnow


class Machine(Base, TimestampMixin):
    __tablename__ = "machines"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    facility_id: Mapped[int] = mapped_column(ForeignKey("facilities.id"), index=True)
    code: Mapped[str] = mapped_column(String(20))  # human-facing ID, e.g. "P-104"
    name: Mapped[str] = mapped_column(String(160))
    equipment_type: Mapped[str] = mapped_column(String(40), index=True)
    manufacturer: Mapped[str] = mapped_column(String(120))
    model: Mapped[str] = mapped_column(String(120))
    serial_number: Mapped[str | None] = mapped_column(String(80))
    location: Mapped[str] = mapped_column(String(160))  # line / bay within the facility
    criticality: Mapped[str] = mapped_column(String(20), default="medium")  # low|medium|high
    status: Mapped[str] = mapped_column(String(20), default="running", index=True)
    installed_on: Mapped[date | None] = mapped_column(Date)
    maintenance_interval_days: Mapped[int] = mapped_column(Integer, default=90)
    # Schedule-based due date (last service + interval). Not a model prediction.
    next_maintenance_due: Mapped[date | None] = mapped_column(Date)

    facility: Mapped["Facility"] = relationship()  # noqa: F821
    components: Mapped[list["Component"]] = relationship(
        back_populates="machine", cascade="all, delete-orphan"
    )

    __table_args__ = (Index("ux_machine_org_code", "organization_id", "code", unique=True),)


class Component(Base, TimestampMixin):
    __tablename__ = "components"

    id: Mapped[int] = mapped_column(primary_key=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machines.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    category: Mapped[str] = mapped_column(String(60))  # bearing, seal, impeller, ...
    part_number: Mapped[str | None] = mapped_column(String(80))
    installed_on: Mapped[date | None] = mapped_column(Date)
    expected_life_hours: Mapped[int | None] = mapped_column(Integer)

    machine: Mapped[Machine] = relationship(back_populates="components")


class SensorReading(Base):
    """Time-series telemetry. A TimescaleDB hypertable on PostgreSQL (see migrations).

    The primary key includes the time column, as hypertables require.
    """

    __tablename__ = "sensor_readings"

    machine_id: Mapped[int] = mapped_column(ForeignKey("machines.id"), primary_key=True)
    ts: Mapped[datetime] = mapped_column(UTCDateTime, primary_key=True)
    temperature_c: Mapped[float | None] = mapped_column(Float)
    vibration_mm_s: Mapped[float | None] = mapped_column(Float)
    pressure_bar: Mapped[float | None] = mapped_column(Float)
    speed_rpm: Mapped[float | None] = mapped_column(Float)
    load_pct: Mapped[float | None] = mapped_column(Float)
    # "simulated" | "dataset:<name>" | "live". Shown in the UI so simulated data is never
    # mistaken for real sensor data.
    source: Mapped[str] = mapped_column(String(40), default="simulated")
    # Raw dataset channels for replayed benchmark engines (e.g. the C-MAPSS sensors).
    features: Mapped[dict | None] = mapped_column(JSON)

    __table_args__ = (Index("ix_sensor_readings_ts", "ts"),)


class ModelVersion(Base, TimestampMixin):
    __tablename__ = "model_versions"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))  # e.g. "rul-xgboost"
    version: Mapped[str] = mapped_column(String(40))
    task: Mapped[str] = mapped_column(String(40))  # rul | anomaly | fault_classification
    algorithm: Mapped[str] = mapped_column(String(60))
    dataset: Mapped[str | None] = mapped_column(String(80))
    mlflow_run_id: Mapped[str | None] = mapped_column(String(64))
    metrics: Mapped[dict | None] = mapped_column(JSON)  # measured on the held-out test split
    stage: Mapped[str] = mapped_column(String(20), default="staging")
    trained_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    __table_args__ = (Index("ux_model_name_version", "name", "version", unique=True),)


class Prediction(Base):
    __tablename__ = "predictions"

    id: Mapped[int] = mapped_column(primary_key=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machines.id"))
    model_version_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"))
    ts: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    rul_hours: Mapped[float | None] = mapped_column(Float)
    failure_probability: Mapped[float | None] = mapped_column(Float)
    health_score: Mapped[float | None] = mapped_column(Float)  # 0-100
    predicted_failure_category: Mapped[str | None] = mapped_column(String(60))
    shap_values: Mapped[dict | None] = mapped_column(JSON)

    __table_args__ = (Index("ix_predictions_machine_ts", "machine_id", "ts"),)


class Anomaly(Base):
    __tablename__ = "anomalies"

    id: Mapped[int] = mapped_column(primary_key=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machines.id"))
    model_version_id: Mapped[int | None] = mapped_column(ForeignKey("model_versions.id"))
    ts: Mapped[datetime] = mapped_column(UTCDateTime)
    score: Mapped[float] = mapped_column(Float)
    sensor: Mapped[str | None] = mapped_column(String(40))
    description: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("ix_anomalies_machine_ts", "machine_id", "ts"),)
