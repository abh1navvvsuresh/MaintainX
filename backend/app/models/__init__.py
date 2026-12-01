"""Import every model so Base.metadata is complete for Alembic and create_all."""

from app.models.assets import (
    Anomaly,
    Component,
    Machine,
    ModelVersion,
    Prediction,
    SensorReading,
)
from app.models.operations import (
    AgentExecution,
    AgentMessage,
    Alert,
    ApprovalRecord,
    Document,
    DocumentChunk,
    MaintenanceRecord,
    SparePart,
    Technician,
    WorkOrder,
)
from app.models.org import AuditLog, Facility, Organization, User
from app.models.system import AppSetting, CopilotMessage

__all__ = [
    "AppSetting",
    "CopilotMessage",
    "AgentExecution",
    "AgentMessage",
    "Alert",
    "Anomaly",
    "ApprovalRecord",
    "AuditLog",
    "Component",
    "Document",
    "DocumentChunk",
    "Facility",
    "Machine",
    "MaintenanceRecord",
    "ModelVersion",
    "Organization",
    "Prediction",
    "SensorReading",
    "SparePart",
    "Technician",
    "User",
    "WorkOrder",
]
