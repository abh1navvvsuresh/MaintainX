"""Deterministic tools the agents call. Every number an agent reports comes from here:
database queries, telemetry statistics and knowledge-base retrieval. No tool invents data.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta
from statistics import fmean

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.session import utcnow
from app.models import (
    Alert,
    Anomaly,
    Document,
    DocumentChunk,
    Machine,
    MaintenanceRecord,
    ModelVersion,
    Prediction,
    SensorReading,
    SparePart,
    Technician,
    WorkOrder,
)
from app.rag.index import KnowledgeIndex
from app.services.machines import equipment_label
from app.telemetry.features import SENSOR_LABELS, residuals
from app.telemetry.profiles import SENSOR_KEYS, EquipmentType


@dataclass(frozen=True)
class FaultMode:
    key: str
    title: str  # troubleshooting section heading in every manual
    procedure: str  # maintenance procedure code in every manual
    code_family: str  # fault code family, e.g. BRG -> P-BRG-01
    component: str
    specialty_keywords: tuple[str, ...]  # technician specialties suited to the repair


FAULT_MODES: dict[str, FaultMode] = {
    m.key: m
    for m in (
        FaultMode("bearing_wear", "Rising vibration with rising temperature", "MP-01", "BRG-01", "bearing", ("rotating", "turbo", "engine")),
        FaultMode("imbalance", "Sudden step increase in vibration", "MP-02", "VIB-02", "rotor", ("rotating", "turbo", "engine")),
        FaultMode("overheating", "Temperature climbing at normal vibration", "MP-03", "TMP-03", "cooling", ("rotating", "hydraulic", "electrical", "turbo")),
        FaultMode("pressure_leak", "Loss of discharge pressure", "MP-04", "PRS-04", "seal", ("hydraulic", "pneumatic", "rotating")),
        FaultMode("speed_drop", "Loss of shaft speed and load", "MP-05", "SPD-05", "drive", ("electrical", "rotating", "engine")),
    )
}
SEVERITY_ORDER = ["low", "medium", "high", "critical"]


def fault_code(equipment_type: str, mode: FaultMode) -> str:
    return f"{EquipmentType(equipment_type).name[0]}-{mode.code_family}"


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _pos(value: float, scale: float) -> float:
    return _clamp(value / scale)


# ---------- machine context ----------

def machine_context(db: Session, machine: Machine) -> dict:
    prediction = db.execute(
        select(Prediction, ModelVersion).join(ModelVersion, ModelVersion.id == Prediction.model_version_id)
        .where(Prediction.machine_id == machine.id).order_by(Prediction.ts.desc()).limit(1)
    ).first()
    explained = db.scalar(
        select(Prediction).where(Prediction.machine_id == machine.id, Prediction.shap_values.is_not(None))
        .order_by(Prediction.ts.desc()).limit(1)
    )
    last_service = db.scalar(select(func.max(MaintenanceRecord.performed_at)).where(MaintenanceRecord.machine_id == machine.id))
    anomalies_24h = db.scalar(
        select(func.count()).select_from(Anomaly).where(Anomaly.machine_id == machine.id, Anomaly.ts >= utcnow() - timedelta(hours=24))
    ) or 0
    return {
        "code": machine.code, "name": machine.name, "equipment_type": machine.equipment_type,
        "equipment_label": equipment_label(machine.equipment_type), "manufacturer": machine.manufacturer,
        "model": machine.model, "location": machine.location, "criticality": machine.criticality, "status": machine.status,
        "last_service": last_service.isoformat() if last_service else None,
        "anomalies_24h": anomalies_24h,
        "prediction": {
            "rul_hours": prediction[0].rul_hours, "failure_probability": prediction[0].failure_probability,
            "health_score": prediction[0].health_score, "model": f"{prediction[1].name} {prediction[1].version}",
            "scored_at": prediction[0].ts.isoformat(),
        } if prediction else None,
        "shap": (explained.shap_values or {}).get("contributions", [])[:5] if explained else [],
    }


# ---------- telemetry analysis ----------

def telemetry_signature(db: Session, machine: Machine, window: int = 60) -> dict:
    """Load-compensated deviation statistics over the most recent operating readings, and
    how well each fault mode's known pattern matches them (condition monitoring guideline)."""
    if machine.equipment_type == EquipmentType.TURBOFAN.value:
        return {"supported": False, "reason": "Turbofans replay benchmark data without per-sensor residual models.", "scores": {}}
    rows = db.scalars(
        select(SensorReading).where(SensorReading.machine_id == machine.id, SensorReading.speed_rpm > 0)
        .order_by(SensorReading.ts.desc()).limit(window)
    ).all()[::-1]
    if len(rows) < 12:
        return {"supported": False, "reason": f"Only {len(rows)} operating readings available; at least 12 are needed.", "scores": {}}
    result = signature_from_readings(machine.equipment_type, [{k: getattr(r, k) for k in (*SENSOR_KEYS, "load_pct")} for r in rows])
    return {"supported": True, "readings": len(rows), "from": rows[0].ts.isoformat(), "to": rows[-1].ts.isoformat(), **result}


def signature_from_readings(equipment_type: str, readings: list[dict]) -> dict:
    """Pure part of the telemetry analysis, so it can be evaluated offline (app.agents.evaluate)."""
    z_rows = [residuals(equipment_type, r) for r in readings]
    series = {s: [z[s] for z in z_rows] for s in SENSOR_KEYS}

    def mean(values: list[float]) -> float:
        return fmean(values) if values else 0.0

    def suddenness(values: list[float]) -> float:
        """How step-like the change across the window is. Compares the best single-step fit
        (two flat levels) with a straight-line fit: a step (imbalance) fits a step far
        better (ratio near 0.1-0.4), a wear ramp fits both about equally (ratio near 1).
        Measured on 90 simulated runs per fault: wear p10 0.87, imbalance p90 0.39.
        Ratio <= 0.4 maps to 1 (sudden), >= 0.75 to 0 (gradual)."""
        n = len(values)
        if n < 12 or abs(mean(values[-6:]) - mean(values[: n // 3])) < 2:
            return 0.0
        t_mean, v_mean = (n - 1) / 2, mean(values)
        slope = sum((t - t_mean) * (v - v_mean) for t, v in enumerate(values)) / sum((t - t_mean) ** 2 for t in range(n))
        sse_line = sum((v - (v_mean + slope * (t - t_mean))) ** 2 for t, v in enumerate(values)) or 1e-9
        sse_step = min(
            sum((x - mean(values[:k])) ** 2 for x in values[:k]) + sum((x - mean(values[k:])) ** 2 for x in values[k:])
            for k in range(3, n - 2)
        )
        return _clamp((0.75 - sse_step / sse_line) / 0.35)

    stats = {}
    for sensor, values in series.items():
        recent = mean(values[-6:])
        baseline = mean(values[: max(6, len(values) // 3)])
        stats[sensor] = {
            "recent_sigma": round(recent, 2),
            "baseline_sigma": round(baseline, 2),
            "change_sigma": round(recent - baseline, 2),
            "suddenness": round(suddenness(values), 2),
        }

    vib, temp, pres, speed = (stats[s]["recent_sigma"] for s in ("vibration_mm_s", "temperature_c", "pressure_bar", "speed_rpm"))
    sudden = stats["vibration_mm_s"]["suddenness"]
    scores = {
        "bearing_wear": (0.5 * _pos(vib, 6) + 0.3 * _pos(temp, 4) + 0.2 * _pos(-pres, 3)) * (1 - 0.6 * sudden),
        "imbalance": _pos(vib, 6) * (1 - _pos(abs(temp), 4)) * (0.4 + 0.6 * sudden),
        "overheating": _pos(temp, 6) * (1 - _pos(vib, 6)),
        "pressure_leak": _pos(-pres, 6) * (1 - 0.5 * _pos(abs(temp), 6)),
        "speed_drop": _pos(-speed, 6),
    }
    observations = []
    for sensor in SENSOR_KEYS:
        st = stats[sensor]
        if abs(st["recent_sigma"]) >= 3:
            direction = "above" if st["recent_sigma"] > 0 else "below"
            pace = "suddenly" if st["suddenness"] >= 0.6 else "gradually"
            observations.append(
                f"{SENSOR_LABELS[sensor]} is {abs(st['recent_sigma']):.1f} standard deviations {direction} expected for the load "
                f"(earlier in the window: {st['baseline_sigma']:+.1f}); the change developed {pace}."
            )
    if not observations:
        observations.append("No sensor is more than 3 standard deviations from its expected value in the recent readings.")
    return {"sensors": stats, "scores": {k: round(v, 3) for k, v in scores.items()}, "observations": observations}


def symptom_text(alert: Alert | None, signature: dict | None, label: str) -> str:
    """A plain-language symptom description used as the retrieval query."""
    parts: list[str] = []
    sigma = (alert.evidence or {}).get("residual_sigma") if alert else None
    source = sigma or ({s: v["recent_sigma"] for s, v in (signature or {}).get("sensors", {}).items()})
    for sensor, value in sorted((source or {}).items(), key=lambda kv: -abs(kv[1])):
        if abs(value) >= 3:
            parts.append(f"{SENSOR_LABELS[sensor].lower()} {'rising' if value > 0 else 'falling'}")
    if alert and (alert.evidence or {}).get("description"):
        parts.append(alert.evidence["description"])
    return f"{label}: " + ("; ".join(parts) if parts else "abnormal operation")


# ---------- knowledge ----------

def retrieve(index: KnowledgeIndex, query: str, **filters) -> list[dict]:  # type: ignore[no-untyped-def]
    status = index.status()
    mode = "hybrid_rerank" if status["dense_available"] and status["reranker_available"] else "hybrid" if status["dense_available"] else "bm25"
    return [hit.as_dict() | {"mode": mode} for hit in index.search(query, mode=mode, **filters)]


def manual_section(db: Session, equipment_type: str, heading_prefix: str) -> dict | None:
    """Exact lookup of a manual section by heading, e.g. 'MP-01' or a troubleshooting title."""
    row = db.execute(
        select(DocumentChunk, Document).join(Document, Document.id == DocumentChunk.document_id)
        .where(Document.equipment_type == equipment_type, Document.doc_type == "manual",
               DocumentChunk.heading.like(f"%{heading_prefix}%"))
        .order_by(DocumentChunk.ordinal).limit(1)
    ).first()
    if row is None:
        return None
    chunk, document = row
    page = f", p. {chunk.page}" if chunk.page else ""
    return {"chunk_id": chunk.id, "document_id": document.id, "title": document.title, "filename": document.filename,
            "heading": chunk.heading, "page": chunk.page, "text": chunk.text,
            "citation": f"{document.title}, § {chunk.heading}{page}"}


def safety_sections(db: Session, equipment_type: str) -> list[dict]:
    found = [manual_section(db, equipment_type, "Safety precautions")]
    row = db.execute(
        select(DocumentChunk, Document).join(Document, Document.id == DocumentChunk.document_id)
        .where(Document.doc_type == "safety", DocumentChunk.heading.like("%SP-01%")).limit(1)
    ).first()
    if row:
        chunk, document = row
        found.append({"chunk_id": chunk.id, "document_id": document.id, "title": document.title, "filename": document.filename,
                      "heading": chunk.heading, "page": chunk.page, "text": chunk.text,
                      "citation": f"{document.title}, § {chunk.heading}"})
    return [f for f in found if f]


def parse_procedure(text: str) -> dict:
    """Numbered steps from a procedure passage. Handles "1." and "1" numbering (PDF lists
    lose the full stop) and steps wrapped over several lines."""
    steps: list[str] = []
    for line in text.splitlines():
        match = re.match(r"^\s*(\d{1,2})[.)]?\s+(.+)$", line)
        if match and int(match.group(1)) == len(steps) + 1:
            steps.append(match.group(2).strip())
        elif steps and line.strip():
            steps[-1] = f"{steps[-1]} {line.strip()}"
    hours = re.search(r"Estimated duration (\d+(?:\.\d+)?) hours?", text)
    parts = re.findall(r"\b([A-Z]{2,5}-[A-Z0-9]{2,8})\b", text)
    return {
        "steps": steps,
        "estimated_hours": float(hours.group(1)) if hours else None,
        "part_numbers": sorted({p for p in parts if not re.match(r"^(SP|MP)-\d", p)}),
    }


def parts_status(db: Session, organization_id: int, part_numbers: list[str]) -> list[dict]:
    rows = {p.part_number: p for p in db.scalars(
        select(SparePart).where(SparePart.organization_id == organization_id, SparePart.part_number.in_(part_numbers))
    )}
    return [
        {"part_number": pn, "name": rows[pn].name, "on_hand": rows[pn].quantity_on_hand, "lead_time_days": rows[pn].lead_time_days,
         "unit_cost": rows[pn].unit_cost, "in_stock": rows[pn].quantity_on_hand > 0}
        if pn in rows else {"part_number": pn, "name": None, "on_hand": 0, "lead_time_days": None, "unit_cost": None, "in_stock": False, "unknown": True}
        for pn in part_numbers
    ]


def technician_options(db: Session, machine: Machine, mode: FaultMode) -> list[dict]:
    open_counts = dict(db.execute(
        select(WorkOrder.technician_id, func.count()).where(
            WorkOrder.technician_id.is_not(None), WorkOrder.completion_status.in_(("not_started", "in_progress")),
            WorkOrder.approval_status.in_(("approved", "pending_approval")),
        ).group_by(WorkOrder.technician_id)
    ).all())
    options = []
    for tech in db.scalars(select(Technician).where(Technician.organization_id == machine.organization_id)):
        specialty_match = any(k in tech.specialty.lower() for k in mode.specialty_keywords)
        same_site = tech.facility_id == machine.facility_id
        score = 2 * specialty_match + 1.5 * same_site + (1 if tech.is_available else -5) - 0.5 * open_counts.get(tech.id, 0)
        options.append({"id": tech.id, "name": tech.full_name, "specialty": tech.specialty, "shift": tech.shift,
                        "available": tech.is_available, "same_site": same_site, "specialty_match": specialty_match,
                        "open_work_orders": open_counts.get(tech.id, 0), "score": round(score, 2)})
    return sorted(options, key=lambda t: -t["score"])


def similar_incidents(index: KnowledgeIndex, machine: Machine, mode: FaultMode) -> list[dict]:
    hits = retrieve(index, f"corrective maintenance {mode.component} replaced {equipment_label(machine.equipment_type)}",
                    doc_type="repair_record", equipment_type=machine.equipment_type, top_k=4)
    return [h for h in hits if "corrective" in h["text"].lower() or mode.component in h["text"].lower()][:3]
