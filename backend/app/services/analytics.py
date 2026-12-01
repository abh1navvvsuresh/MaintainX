"""Reliability, cost and AI-quality analytics. Every figure is computed from stored rows;
anything that is an estimate rather than a measurement says so in its `basis`."""

from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from datetime import timedelta
from statistics import fmean

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import BACKEND_DIR
from app.database.session import utcnow
from app.models import (
    AgentExecution,
    Alert,
    Facility,
    Machine,
    MaintenanceRecord,
    ModelVersion,
    Prediction,
    Technician,
    WorkOrder,
)
from app.services.machines import equipment_label


def _records(db: Session, org_id: int, days: int) -> list[tuple[MaintenanceRecord, Machine]]:
    since = utcnow() - timedelta(days=days)
    return list(db.execute(
        select(MaintenanceRecord, Machine).join(Machine, Machine.id == MaintenanceRecord.machine_id)
        .where(Machine.organization_id == org_id, MaintenanceRecord.performed_at >= since)
        .order_by(MaintenanceRecord.performed_at)
    ).all())


def _month(dt) -> str:  # type: ignore[no-untyped-def]
    return dt.strftime("%Y-%m")


def summary(db: Session, org_id: int, days: int) -> dict:
    rows = _records(db, org_id, days)
    machines = list(db.scalars(select(Machine).where(Machine.organization_id == org_id)))
    facilities = {f.id: f for f in db.scalars(select(Facility).where(Facility.organization_id == org_id))}
    corrective = [(r, m) for r, m in rows if r.kind == "corrective"]
    window_hours = days * 24

    # ---- reliability
    per_machine: dict[int, dict] = defaultdict(lambda: {"failures": 0, "downtime": 0.0, "cost": 0.0, "jobs": 0})
    for r, m in rows:
        entry = per_machine[m.id]
        entry["jobs"] += 1
        entry["downtime"] += r.downtime_hours or 0
        entry["cost"] += r.cost or 0
        if r.kind == "corrective":
            entry["failures"] += 1
    mttr = fmean([r.downtime_hours for r, _ in corrective if r.downtime_hours is not None]) if corrective else None
    mtbf = (len(machines) * window_hours / len(corrective)) if corrective else None
    by_machine = sorted(
        [{"code": m.code, "name": m.name, "equipment_label": equipment_label(m.equipment_type),
          "downtime_hours": round(per_machine[m.id]["downtime"], 1), "failures": per_machine[m.id]["failures"],
          "cost": round(per_machine[m.id]["cost"], 2), "jobs": per_machine[m.id]["jobs"],
          "mtbf_hours": round(window_hours / per_machine[m.id]["failures"], 0) if per_machine[m.id]["failures"] else None}
         for m in machines],
        key=lambda x: -x["downtime_hours"],
    )

    def group(key_fn, value_fn, source=rows) -> list[dict]:  # type: ignore[no-untyped-def]
        totals: dict[str, float] = defaultdict(float)
        for r, m in source:
            totals[key_fn(r, m)] += value_fn(r)
        return [{"key": k, "value": round(v, 2)} for k, v in sorted(totals.items(), key=lambda kv: -kv[1])]

    downtime = {
        "total_hours": round(sum(r.downtime_hours or 0 for r, _ in rows), 1),
        "by_kind": group(lambda r, m: r.kind, lambda r: r.downtime_hours or 0),
        "by_facility": group(lambda r, m: facilities[m.facility_id].name, lambda r: r.downtime_hours or 0),
        "by_month": sorted(group(lambda r, m: _month(r.performed_at), lambda r: r.downtime_hours or 0), key=lambda x: x["key"]),
    }
    failures = {
        "count": len(corrective),
        "by_component": group(lambda r, m: (r.component_category or "unspecified").replace("_", " "), lambda r: 1, corrective),
        "by_equipment": group(lambda r, m: equipment_label(m.equipment_type), lambda r: 1, corrective),
        "by_month": sorted(group(lambda r, m: _month(r.performed_at), lambda r: 1, corrective), key=lambda x: x["key"]),
    }
    costs = {
        "total": round(sum(r.cost or 0 for r, _ in rows), 2),
        "by_kind": group(lambda r, m: r.kind, lambda r: r.cost or 0),
        "by_equipment": group(lambda r, m: equipment_label(m.equipment_type), lambda r: r.cost or 0),
        "by_month": sorted(group(lambda r, m: _month(r.performed_at), lambda r: r.cost or 0), key=lambda x: x["key"]),
        "corrective_share": round(sum(r.cost or 0 for r, _ in corrective) / max(1, sum(r.cost or 0 for r, _ in rows)), 3),
    }

    # ---- estimated downtime avoided: AI work orders completed before the machine failed,
    # compared with the average downtime of corrective repairs. An estimate, not a measurement.
    ai_done = list(db.execute(
        select(WorkOrder, MaintenanceRecord).join(MaintenanceRecord, MaintenanceRecord.work_order_id == WorkOrder.id)
        .where(WorkOrder.organization_id == org_id, WorkOrder.origin == "ai", WorkOrder.completion_status == "completed",
               WorkOrder.completed_at >= utcnow() - timedelta(days=days))
    ).all())
    baseline = mttr or 0
    avoided = sum(max(0.0, baseline - (rec.downtime_hours or 0)) for _, rec in ai_done) if baseline else 0.0

    # ---- alerts
    since = utcnow() - timedelta(days=days)
    alerts = list(db.scalars(select(Alert).where(Alert.organization_id == org_id, Alert.created_at >= since)))
    resolved = [a for a in alerts if a.status == "resolved" and a.resolution in ("repaired", "false_alarm")]
    ack_minutes = [(a.acknowledged_at - a.created_at).total_seconds() / 60 for a in alerts if a.acknowledged_at]
    alert_stats = {
        "count": len(alerts),
        "by_category": [{"key": k, "value": v} for k, v in sorted(_count(a.category for a in alerts).items(), key=lambda kv: -kv[1])],
        "by_severity": [{"key": k, "value": v} for k, v in _count(a.severity for a in alerts).items()],
        "precision": round(sum(a.resolution == "repaired" for a in resolved) / len(resolved), 3) if resolved else None,
        "precision_basis": f"{len(resolved)} alerts resolved as repaired or false alarm",
        "mean_minutes_to_acknowledge": round(fmean(ack_minutes), 1) if ack_minutes else None,
        "open": sum(a.status in ("open", "acknowledged") for a in alerts),
    }

    # ---- agents
    executions = list(db.scalars(select(AgentExecution).where(AgentExecution.organization_id == org_id, AgentExecution.started_at >= since)))
    feedback = list(db.scalars(select(WorkOrder.diagnosis_feedback).where(
        WorkOrder.organization_id == org_id, WorkOrder.origin == "ai", WorkOrder.diagnosis_feedback.is_not(None))))
    finished = [e for e in executions if e.finished_at]
    decided = [e for e in executions if e.status in ("completed", "rejected")]
    agent_stats = {
        "runs": len(executions),
        "by_status": [{"key": k, "value": v} for k, v in _count(e.status for e in executions).items()],
        "approval_rate": round(sum(e.status == "completed" for e in decided) / len(decided), 3) if decided else None,
        "diagnosis_accuracy": round(sum({"correct": 1, "partly": 0.5}.get(f, 0) for f in feedback) / len(feedback), 3) if feedback else None,
        "accuracy_basis": f"{len(feedback)} completed repairs with technician feedback",
        "mean_minutes_to_decision": round(fmean([(e.finished_at - e.started_at).total_seconds() / 60 for e in finished]), 1) if finished else None,
        "low_confidence_runs": sum(bool(((e.diagnosis or {}).get("critique") or {}).get("low_confidence")) for e in executions),
    }

    return {
        "window_days": days, "generated_at": utcnow(), "machines": len(machines),
        "data_sources": sorted({r.source for r, _ in rows}),
        "reliability": {"mtbf_hours": round(mtbf, 0) if mtbf else None, "mttr_hours": round(mttr, 1) if mttr else None,
                        "availability": round(1 - downtime["total_hours"] / max(1, len(machines) * window_hours), 4),
                        "basis": "MTBF = machine-hours in the window / corrective repairs. MTTR = mean downtime of corrective repairs."},
        "downtime": downtime, "failures": failures, "costs": costs, "by_machine": by_machine,
        "downtime_avoided": {"hours": round(avoided, 1), "work_orders": len(ai_done),
                             "basis": "Estimate: for each completed AI work order, average corrective downtime minus the downtime actually recorded."},
        "alerts": alert_stats, "agents": agent_stats, "models": model_quality(db, org_id), "retrieval": retrieval_quality(),
    }


def _count(values) -> dict[str, int]:  # type: ignore[no-untyped-def]
    out: dict[str, int] = defaultdict(int)
    for value in values:
        out[value] += 1
    return dict(out)


def model_quality(db: Session, org_id: int) -> dict:
    """Benchmark test metrics, plus live accuracy of the simulator RUL model against the
    simulator's ground truth recorded with each stored prediction."""
    production = {m.name: (m.metrics or {}) for m in db.scalars(select(ModelVersion).where(ModelVersion.stage != "archived"))}
    rows = db.execute(
        select(Prediction.rul_hours, Prediction.shap_values).join(Machine, Machine.id == Prediction.machine_id)
        .where(Machine.organization_id == org_id, Prediction.shap_values.is_not(None))
    ).all()
    live = []
    for rul, shap in rows:
        bench = (shap or {}).get("benchmark") or {}
        if bench.get("source") == "simulator" and bench.get("true_rul_hours") is not None and rul is not None:
            live.append(abs(rul - min(bench["true_rul_hours"], bench.get("rul_cap_hours", 24))))
    benchmark = (production.get("rul-xgboost") or {}).get("test")
    return {
        "benchmark_rul": benchmark,
        "benchmark_failure": (production.get("failure-xgboost") or {}).get("test"),
        "live_simulated_rul_mae_hours": round(fmean(live), 2) if live else None,
        "live_predictions_compared": len(live),
    }


def retrieval_quality() -> dict | None:
    path = BACKEND_DIR / "data" / "rag_evaluation.json"
    if not path.exists():
        return None
    report = json.loads(path.read_text(encoding="utf-8"))
    best = report["modes"].get("hybrid_rerank") or next(iter(report["modes"].values()))
    return {"evaluated_at": report["evaluated_at"], "questions": report["questions"], **best}


# ---------- CSV export ----------

def _safe(value) -> str:  # type: ignore[no-untyped-def]
    """Neutralise spreadsheet formula injection in exported text."""
    text = "" if value is None else str(value)
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def export_csv(db: Session, org_id: int, dataset: str, days: int) -> str:
    since = utcnow() - timedelta(days=days)
    buffer = io.StringIO()
    raw = csv.writer(buffer)

    class _Writer:
        @staticmethod
        def writerow(row: list) -> None:  # type: ignore[type-arg]
            raw.writerow([_safe(cell) for cell in row])

    writer = _Writer()
    if dataset == "maintenance_records":
        writer.writerow(["date", "machine", "kind", "component", "summary", "downtime_hours", "cost", "outcome", "technician", "source"])
        techs = dict(db.execute(select(Technician.id, Technician.full_name)).all())
        for r, m in _records(db, org_id, days):
            writer.writerow([r.performed_at.isoformat(), m.code, r.kind, r.component_category, r.summary, r.downtime_hours, r.cost,
                             r.outcome, techs.get(r.technician_id), r.source])
    elif dataset == "work_orders":
        writer.writerow(["code", "machine", "origin", "priority", "failure_category", "approval", "status", "scheduled_for",
                         "completed_at", "estimated_hours", "diagnosis_feedback"])
        for wo, m in db.execute(select(WorkOrder, Machine).join(Machine, Machine.id == WorkOrder.machine_id)
                                .where(WorkOrder.organization_id == org_id, WorkOrder.created_at >= since).order_by(WorkOrder.id)):
            writer.writerow([wo.code, m.code, wo.origin, wo.priority, wo.failure_category, wo.approval_status, wo.completion_status,
                             wo.scheduled_for, wo.completed_at, wo.estimated_hours, wo.diagnosis_feedback])
    elif dataset == "alerts":
        writer.writerow(["id", "raised", "machine", "category", "severity", "status", "resolution", "acknowledged", "resolved"])
        for a, m in db.execute(select(Alert, Machine).join(Machine, Machine.id == Alert.machine_id)
                               .where(Alert.organization_id == org_id, Alert.created_at >= since).order_by(Alert.id)):
            writer.writerow([a.id, a.created_at, m.code, a.category, a.severity, a.status, a.resolution, a.acknowledged_at, a.resolved_at])
    elif dataset == "downtime_by_machine":
        writer.writerow(["machine", "name", "equipment", "downtime_hours", "failures", "mtbf_hours", "cost", "jobs"])
        for row in summary(db, org_id, days)["by_machine"]:
            writer.writerow([row["code"], row["name"], row["equipment_label"], row["downtime_hours"], row["failures"],
                             row["mtbf_hours"], row["cost"], row["jobs"]])
    else:
        raise KeyError(dataset)
    return buffer.getvalue()


EXPORTS = ("maintenance_records", "work_orders", "alerts", "downtime_by_machine")


def components_overview(db: Session, org_id: int) -> list[dict]:
    from app.models import Component

    now = utcnow()
    replaced: dict[tuple[int, str], object] = {}
    for record in db.scalars(select(MaintenanceRecord).join(Machine, Machine.id == MaintenanceRecord.machine_id)
                             .where(Machine.organization_id == org_id).order_by(MaintenanceRecord.performed_at)):
        for category in record.replaced_components or []:
            replaced[(record.machine_id, category)] = record.performed_at
    out = []
    for component, machine in db.execute(select(Component, Machine).join(Machine, Machine.id == Component.machine_id)
                                          .where(Machine.organization_id == org_id).order_by(Machine.code, Component.name)):
        since = replaced.get((machine.id, component.category))
        if since is not None:
            hours = (now - since).total_seconds() / 3600
        elif component.installed_on:
            hours = (now.date() - component.installed_on).days * 24
        else:
            hours = None
        used = hours / component.expected_life_hours if hours is not None and component.expected_life_hours else None
        out.append({"id": component.id, "machine_code": machine.code, "machine_name": machine.name,
                    "equipment_label": equipment_label(machine.equipment_type), "name": component.name, "category": component.category,
                    "part_number": component.part_number, "expected_life_hours": component.expected_life_hours,
                    "hours_in_service": round(hours) if hours is not None else None, "life_used": round(used, 3) if used is not None else None,
                    "since": "last replacement" if since else "installation", "last_replaced": since})
    return out


def calendar(db: Session, org_id: int, start, end) -> list[dict]:  # type: ignore[no-untyped-def]
    events = []
    for wo, m in db.execute(select(WorkOrder, Machine).join(Machine, Machine.id == WorkOrder.machine_id).where(
            WorkOrder.organization_id == org_id, WorkOrder.scheduled_for >= start, WorkOrder.scheduled_for < end,
            WorkOrder.approval_status.in_(("approved", "pending_approval")), WorkOrder.completion_status != "cancelled")):
        events.append({"kind": "work_order", "id": wo.id, "code": wo.code, "date": wo.scheduled_for, "machine_code": m.code,
                       "machine_name": m.name, "priority": wo.priority, "approval_status": wo.approval_status,
                       "completion_status": wo.completion_status, "estimated_hours": wo.estimated_hours})
    for m in db.scalars(select(Machine).where(Machine.organization_id == org_id, Machine.next_maintenance_due >= start.date(),
                                              Machine.next_maintenance_due < end.date())):
        events.append({"kind": "service_due", "id": m.id, "code": m.code, "date": m.next_maintenance_due, "machine_code": m.code,
                       "machine_name": m.name, "priority": m.criticality, "interval_days": m.maintenance_interval_days})
    return sorted(events, key=lambda e: str(e["date"]))
