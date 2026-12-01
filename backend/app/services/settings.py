"""Organization settings that administrators can change while the system runs.

Each key has a default, a validator and the role allowed to change it. Values live in the
app_settings table; a missing row means the default applies.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError, NotFoundError
from app.models import AppSetting


class InvalidSetting(AppError):
    status_code = 422
    code = "invalid_setting"


@dataclass(frozen=True)
class SettingSpec:
    key: str
    group: str  # detection | agents | data | organization
    label: str
    description: str
    default: Any
    kind: str  # number | integer | boolean | choices | text
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] = ()


SPECS: dict[str, SettingSpec] = {
    spec.key: spec
    for spec in (
        SettingSpec("detection.failure_alert_probability", "detection", "Failure-risk alert threshold",
                    "Predicted failure probability that raises a critical failure-risk alert (after 3 consecutive readings).",
                    0.70, "number", 0.3, 0.99),
        SettingSpec("detection.anomaly_sustain", "detection", "Anomaly readings before alerting",
                    "Consecutive anomaly-model flags needed before an anomaly alert. Lower is faster but noisier.",
                    12, "integer", 3, 60),
        SettingSpec("agents.auto_trigger_severities", "agents", "Start an investigation automatically for",
                    "Alert severities that start the agent workflow without a person asking.",
                    ["high", "critical"], "choices", choices=("medium", "high", "critical")),
        SettingSpec("agents.max_revisions", "agents", "Critic revision limit",
                    "How many times the critic may send a diagnosis back before it goes to an engineer as low-confidence.",
                    2, "integer", 0, 5),
        SettingSpec("agents.min_confidence", "agents", "Minimum diagnosis confidence",
                    "The critic rejects a diagnosis whose top hypothesis is below this confidence.",
                    0.40, "number", 0.1, 0.95),
        SettingSpec("data.telemetry_retention_days", "data", "Telemetry retention",
                    "Simulated sensor readings older than this many days are deleted. Benchmark replays are kept.",
                    14, "integer", 1, 365),
        SettingSpec("organization.display_name", "organization", "Organization display name",
                    "Shown in the sidebar and on reports.", "", "text"),
    )
}


def _validate(spec: SettingSpec, value: Any) -> Any:
    if spec.kind in ("number", "integer"):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise InvalidSetting(f"{spec.label} must be a number")
        if spec.kind == "integer" and int(value) != value:
            raise InvalidSetting(f"{spec.label} must be a whole number")
        if (spec.minimum is not None and value < spec.minimum) or (spec.maximum is not None and value > spec.maximum):
            raise InvalidSetting(f"{spec.label} must be between {spec.minimum:g} and {spec.maximum:g}")
        return int(value) if spec.kind == "integer" else float(value)
    if spec.kind == "boolean":
        if not isinstance(value, bool):
            raise InvalidSetting(f"{spec.label} must be true or false")
        return value
    if spec.kind == "choices":
        if not isinstance(value, list) or any(v not in spec.choices for v in value):
            raise InvalidSetting(f"{spec.label} must be a list drawn from: {', '.join(spec.choices)}")
        return sorted(set(value), key=spec.choices.index)
    if not isinstance(value, str) or len(value) > 120:
        raise InvalidSetting(f"{spec.label} must be text of at most 120 characters")
    return value.strip()


def get_setting(db: Session, organization_id: int, key: str) -> Any:
    spec = SPECS[key]
    row = db.scalar(select(AppSetting).where(AppSetting.organization_id == organization_id, AppSetting.key == key))
    return spec.default if row is None else row.value


def all_settings(db: Session, organization_id: int) -> list[dict]:
    rows = {r.key: r for r in db.scalars(select(AppSetting).where(AppSetting.organization_id == organization_id))}
    return [
        {
            "key": spec.key, "group": spec.group, "label": spec.label, "description": spec.description,
            "kind": spec.kind, "minimum": spec.minimum, "maximum": spec.maximum, "choices": list(spec.choices),
            "default": spec.default, "value": rows[spec.key].value if spec.key in rows else spec.default,
            "updated_at": rows[spec.key].updated_at if spec.key in rows else None,
        }
        for spec in SPECS.values()
    ]


def set_setting(db: Session, organization_id: int, key: str, value: Any, user_id: int) -> Any:
    spec = SPECS.get(key)
    if spec is None:
        raise NotFoundError(f"Unknown setting '{key}'")
    clean = _validate(spec, value)
    row = db.scalar(select(AppSetting).where(AppSetting.organization_id == organization_id, AppSetting.key == key))
    if row is None:
        db.add(AppSetting(organization_id=organization_id, key=key, value=clean, updated_by_user_id=user_id))
    else:
        row.value, row.updated_by_user_id = clean, user_id
    return clean
