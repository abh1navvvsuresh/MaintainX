"""Maintenance operations, knowledge base and agent workflow records."""

from datetime import datetime

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base, TimestampMixin, UTCDateTime, utcnow


class Technician(Base, TimestampMixin):
    __tablename__ = "technicians"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    facility_id: Mapped[int | None] = mapped_column(ForeignKey("facilities.id"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    full_name: Mapped[str] = mapped_column(String(160))
    specialty: Mapped[str] = mapped_column(String(80))
    shift: Mapped[str] = mapped_column(String(20), default="day")
    is_available: Mapped[bool] = mapped_column(Boolean, default=True)


class SparePart(Base, TimestampMixin):
    __tablename__ = "spare_parts"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    part_number: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(160))
    category: Mapped[str] = mapped_column(String(60))
    compatible_equipment_types: Mapped[list | None] = mapped_column(JSON)
    quantity_on_hand: Mapped[int] = mapped_column(Integer, default=0)
    reorder_level: Mapped[int] = mapped_column(Integer, default=0)
    unit_cost: Mapped[float | None] = mapped_column(Float)
    lead_time_days: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (Index("ux_part_org_number", "organization_id", "part_number", unique=True),)


class Alert(Base, TimestampMixin):
    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machines.id"), index=True)
    prediction_id: Mapped[int | None] = mapped_column(ForeignKey("predictions.id"))
    category: Mapped[str] = mapped_column(String(60))
    severity: Mapped[str] = mapped_column(String(20), index=True)  # low|medium|high|critical
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    title: Mapped[str] = mapped_column(String(200))
    risk_score: Mapped[float | None] = mapped_column(Float)
    evidence: Mapped[dict | None] = mapped_column(JSON)  # sensor evidence + SHAP summary
    assigned_to_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    acknowledged_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # repaired | false_alarm | duplicate | simulation_reset. Feeds alert precision analytics.
    resolution: Mapped[str | None] = mapped_column(String(30))
    resolution_note: Mapped[str | None] = mapped_column(Text)

    machine: Mapped["Machine"] = relationship()  # noqa: F821


class WorkOrder(Base, TimestampMixin):
    __tablename__ = "work_orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)  # e.g. "WO-000123"
    machine_id: Mapped[int] = mapped_column(ForeignKey("machines.id"), index=True)
    alert_id: Mapped[int | None] = mapped_column(ForeignKey("alerts.id"))
    agent_execution_id: Mapped[int | None] = mapped_column(ForeignKey("agent_executions.id"))
    failure_category: Mapped[str | None] = mapped_column(String(60))
    root_cause: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(20), default="medium")
    description: Mapped[str] = mapped_column(Text)
    repair_steps: Mapped[list | None] = mapped_column(JSON)
    required_parts: Mapped[list | None] = mapped_column(JSON)
    safety_precautions: Mapped[list | None] = mapped_column(JSON)
    citations: Mapped[list | None] = mapped_column(JSON)
    estimated_hours: Mapped[float | None] = mapped_column(Float)
    technician_id: Mapped[int | None] = mapped_column(ForeignKey("technicians.id"))
    scheduled_for: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # draft -> pending_approval -> approved | rejected
    approval_status: Mapped[str] = mapped_column(String(24), default="draft", index=True)
    # not_started -> in_progress -> completed | cancelled
    completion_status: Mapped[str] = mapped_column(String(24), default="not_started", index=True)
    # "ai" work orders always start unapproved and require an engineer's sign-off.
    origin: Mapped[str] = mapped_column(String(20), default="manual")  # manual | ai
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    approved_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    approved_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    checklist_state: Mapped[list | None] = mapped_column(JSON)  # one bool per repair step
    # Technician's verdict on the AI root cause after the repair: correct | partly | incorrect.
    diagnosis_feedback: Mapped[str | None] = mapped_column(String(20))

    machine: Mapped["Machine"] = relationship()  # noqa: F821


class MaintenanceRecord(Base, TimestampMixin):
    __tablename__ = "maintenance_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    machine_id: Mapped[int] = mapped_column(ForeignKey("machines.id"), index=True)
    work_order_id: Mapped[int | None] = mapped_column(ForeignKey("work_orders.id"))
    technician_id: Mapped[int | None] = mapped_column(ForeignKey("technicians.id"))
    performed_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    kind: Mapped[str] = mapped_column(String(20))  # preventive | corrective | inspection
    component_category: Mapped[str | None] = mapped_column(String(60))
    summary: Mapped[str] = mapped_column(Text)
    observations: Mapped[str | None] = mapped_column(Text)
    replaced_components: Mapped[list | None] = mapped_column(JSON)
    downtime_hours: Mapped[float | None] = mapped_column(Float)
    cost: Mapped[float | None] = mapped_column(Float)
    outcome: Mapped[str | None] = mapped_column(String(40))  # resolved | partial | not_resolved
    source: Mapped[str] = mapped_column(String(40), default="simulated")


class ApprovalRecord(Base):
    __tablename__ = "approval_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    work_order_id: Mapped[int | None] = mapped_column(ForeignKey("work_orders.id"), index=True)
    agent_execution_id: Mapped[int | None] = mapped_column(ForeignKey("agent_executions.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    subject: Mapped[str] = mapped_column(String(30))  # diagnosis | work_order | schedule
    decision: Mapped[str] = mapped_column(String(30))  # approved | rejected | revise
    comment: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Document(Base, TimestampMixin):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    title: Mapped[str] = mapped_column(String(240))
    filename: Mapped[str] = mapped_column(String(240))
    doc_type: Mapped[str] = mapped_column(String(40))  # manual | spec | fault_codes | ...
    equipment_type: Mapped[str | None] = mapped_column(String(40))
    equipment_model: Mapped[str | None] = mapped_column(String(120))
    version: Mapped[str | None] = mapped_column(String(40))
    content_hash: Mapped[str | None] = mapped_column(String(64))
    page_count: Mapped[int | None] = mapped_column(Integer)
    chunk_count: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|indexed|failed
    uploaded_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    # demo_corpus | maintenance_records | upload. Demo and generated documents are labelled
    # in the UI so they are never mistaken for real manufacturer documentation.
    origin: Mapped[str] = mapped_column(String(30), default="upload", server_default="upload")
    error: Mapped[str | None] = mapped_column(Text)

    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="document", cascade="all, delete-orphan", order_by="DocumentChunk.ordinal"
    )


class DocumentChunk(Base):
    """Chunk text and citation metadata. Embeddings live in Qdrant, keyed by chunk id."""

    __tablename__ = "document_chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    ordinal: Mapped[int] = mapped_column(Integer)
    heading: Mapped[str] = mapped_column(String(300))
    page: Mapped[int | None] = mapped_column(Integer)
    component: Mapped[str | None] = mapped_column(String(40), index=True)
    text: Mapped[str] = mapped_column(Text)

    document: Mapped[Document] = relationship(back_populates="chunks")


class AgentExecution(Base, TimestampMixin):
    __tablename__ = "agent_executions"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    alert_id: Mapped[int | None] = mapped_column(ForeignKey("alerts.id"), index=True)
    machine_id: Mapped[int | None] = mapped_column(ForeignKey("machines.id"))
    thread_id: Mapped[str] = mapped_column(String(64), unique=True)  # LangGraph checkpoint thread
    status: Mapped[str] = mapped_column(String(30), default="running", index=True)
    current_stage: Mapped[str | None] = mapped_column(String(40))
    diagnosis: Mapped[dict | None] = mapped_column(JSON)
    confidence: Mapped[float | None] = mapped_column(Float)
    llm_mode: Mapped[str | None] = mapped_column(String(40))  # provider name or "demo"
    trigger: Mapped[str] = mapped_column(String(30), default="alert", server_default="alert")  # alert | manual | copilot
    requested_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    revisions: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class AgentMessage(Base):
    __tablename__ = "agent_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    execution_id: Mapped[int] = mapped_column(ForeignKey("agent_executions.id"), index=True)
    agent: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(20))  # message | tool_call | retrieval | decision
    content: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict | None] = mapped_column(JSON)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
