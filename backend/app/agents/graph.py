"""The maintenance investigation workflow as a LangGraph state graph.

    triage -> diagnosis -> data_analysis -> planner -> critic --(revise)--> diagnosis
                                                         |
                                                     (proceed)
                                                         v
                                          scheduler -> human_review --(revise)--> diagnosis
                                                         |
                                              (approve / reject)
                                                         v
                                                     finalize -> END

human_review pauses the graph with `interrupt()`; the state is checkpointed and the run
resumes only when an engineer decides. No agent can approve its own work order, and no
node executes a physical action: the output is a work order proposal.

Every node records what it did as AgentMessage rows (shown in the Agent Control Center)
and refreshes the execution's diagnosis snapshot.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import tools
from app.agents.llm import LLMError, LLMProvider, mode_label
from app.database.session import utcnow
from app.models import (
    AgentExecution,
    AgentMessage,
    Alert,
    ApprovalRecord,
    DocumentChunk,
    Machine,
    Technician,
    WorkOrder,
)
from app.rag.index import KnowledgeIndex
from app.services.settings import get_setting

NODES = ["triage", "diagnosis", "data_analysis", "planner", "critic", "scheduler", "human_review", "finalize"]
EDGES = [
    ("triage", "diagnosis", None), ("diagnosis", "data_analysis", None), ("data_analysis", "planner", None),
    ("planner", "critic", None), ("critic", "diagnosis", "revise"), ("critic", "scheduler", "proceed"),
    ("scheduler", "human_review", None), ("human_review", "diagnosis", "revise"),
    ("human_review", "finalize", "approve / reject"),
]
AGENT_LABELS = {
    "triage": "Triage agent", "diagnosis": "Diagnosis agent", "data_analysis": "Data analysis agent",
    "planner": "Maintenance planner", "critic": "Critic", "scheduler": "Scheduler",
    "human_review": "Engineer review", "finalize": "Finalize",
}
EDITABLE_FIELDS = {"priority", "description", "root_cause", "repair_steps", "safety_precautions", "estimated_hours",
                   "technician_id", "scheduled_for"}
DEADLINE_HOURS = {"critical": 8, "high": 24, "medium": 72, "low": 168}


class InvestigationState(TypedDict, total=False):
    execution_id: int
    organization_id: int
    machine_id: int
    alert_id: int | None
    revision: int
    feedback: str | None
    triage: dict
    symptoms: str
    retrieval: list[dict]
    candidates: list[dict]
    signature: dict
    hypotheses: list[dict]
    narrative: dict
    work_order_id: int
    plan: dict
    critique: dict
    schedule: dict
    decision: dict


NARRATIVE_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "root_cause": {"type": "string"},
        "reasoning": {"type": "array", "items": {"type": "string"}},
        "cited_chunk_ids": {"type": "array", "items": {"type": "integer"}},
    },
    "required": ["summary", "root_cause", "reasoning", "cited_chunk_ids"],
    "additionalProperties": False,
}


class Workflow:
    def __init__(self, session_factory: Callable[[], Session], index: KnowledgeIndex, provider: LLMProvider) -> None:
        self.session_factory = session_factory
        self.index = index
        self.provider = provider

    # ---------- recording ----------

    def _record(self, state: InvestigationState, node: str, kind: str, content: str,
                payload: dict | None = None, started: float | None = None, **snapshot: Any) -> None:
        with self.session_factory() as db:
            db.add(AgentMessage(
                execution_id=state["execution_id"], agent=node, kind=kind, content=content, payload=payload,
                duration_ms=int((time.perf_counter() - started) * 1000) if started else None,
            ))
            execution = db.get(AgentExecution, state["execution_id"])
            execution.current_stage = node
            if snapshot:
                execution.diagnosis = {**(execution.diagnosis or {}), **snapshot}
                top = (snapshot.get("hypotheses") or [None])[0]
                if top:
                    execution.confidence = top["confidence"]
            db.commit()

    def _machine(self, db: Session, state: InvestigationState) -> Machine:
        return db.get(Machine, state["machine_id"])

    # ---------- nodes ----------

    def triage(self, state: InvestigationState) -> dict:
        started = time.perf_counter()
        with self.session_factory() as db:
            machine = self._machine(db, state)
            alert = db.get(Alert, state["alert_id"]) if state.get("alert_id") else None
            context = tools.machine_context(db, machine)
            prediction = context["prediction"] or {}
            failure = prediction.get("failure_probability") or 0.0
            rul = prediction.get("rul_hours")
            reasons, severity = [], alert.severity if alert else "medium"
            if alert:
                reasons.append(f"Alert '{alert.title}' raised with severity {alert.severity}.")
            if failure >= 0.4:
                reasons.append(f"Predicted failure probability is {failure:.0%}.")
                floor = "critical" if failure >= 0.7 else "high"
                if tools.SEVERITY_ORDER.index(severity) < tools.SEVERITY_ORDER.index(floor):
                    severity = floor
            if rul is not None and rul <= 24:
                severity = "critical"
                reasons.append(f"Predicted remaining life is {rul:.0f} h.")
            if machine.criticality == "high" and severity == "medium":
                severity = "high"
                reasons.append("The machine is rated high criticality.")
            if context["anomalies_24h"]:
                reasons.append(f"{context['anomalies_24h']} anomalous readings in the last 24 hours.")
            if context["shap"]:
                top = context["shap"][0]
                reasons.append(f"Largest model driver: {top['label']} ({top['shap']:+.1f}).")
            symptoms = tools.symptom_text(alert, None, context["equipment_label"])
        priority = {"critical": "urgent", "high": "high"}.get(severity, "medium")
        triage = {"severity": severity, "priority": priority, "reasons": reasons, "machine": context}
        self._record(state, "triage", "decision", f"Severity {severity}, priority {priority}. " + " ".join(reasons),
                     {"severity": severity, "priority": priority, "prediction": prediction}, started,
                     triage=triage, symptoms=symptoms)
        return {"triage": triage, "symptoms": symptoms, "revision": state.get("revision", 0)}

    def diagnosis(self, state: InvestigationState) -> dict:
        started = time.perf_counter()
        revision = state.get("revision", 0)
        with self.session_factory() as db:
            machine = self._machine(db, state)
            query = state["symptoms"] + (f". Engineer note: {state['feedback']}" if state.get("feedback") else "")
            hits = tools.retrieve(self.index, query, equipment_type=machine.equipment_type, top_k=6 if revision == 0 else 10)
            ranks = {h["chunk_id"]: i for i, h in enumerate(hits, 1)}
            candidates = []
            for mode in tools.FAULT_MODES.values():
                section = tools.manual_section(db, machine.equipment_type, mode.title)
                rank = ranks.get(section["chunk_id"]) if section else None
                candidates.append({
                    "key": mode.key, "title": mode.title, "component": mode.component,
                    "fault_code": tools.fault_code(machine.equipment_type, mode),
                    "section": {k: section[k] for k in ("chunk_id", "citation", "text")} if section else None,
                    "retrieval_rank": rank,
                    "retrieval_score": round(1.0 / (1 + 0.35 * (rank - 1)), 3) if rank else 0.1,
                })
        self._record(state, "diagnosis", "retrieval",
                     f"Searched the knowledge base for: “{query}”. {len(hits)} passages retrieved"
                     + (f" (revision {revision}, wider search)." if revision else "."),
                     {"query": query, "results": [{k: h[k] for k in ("chunk_id", "citation", "scores", "mode")} for h in hits]},
                     started, retrieval=[{k: h[k] for k in ("chunk_id", "citation", "heading", "doc_type", "scores")} for h in hits])
        matched = [c for c in candidates if c["retrieval_rank"]]
        self._record(state, "diagnosis", "message",
                     "Candidate root causes from the manual's troubleshooting sections: "
                     + ", ".join(f"{c['title']} (rank {c['retrieval_rank']})" for c in sorted(matched, key=lambda c: c["retrieval_rank"]))
                     if matched else "No troubleshooting section ranked in the search; all five fault modes stay candidates.",
                     {"candidates": [{k: c[k] for k in ("key", "fault_code", "retrieval_rank", "retrieval_score")} for c in candidates]})
        return {"retrieval": hits, "candidates": candidates}

    def data_analysis(self, state: InvestigationState) -> dict:
        started = time.perf_counter()
        revision = state.get("revision", 0)
        with self.session_factory() as db:
            machine = self._machine(db, state)
            signature = tools.telemetry_signature(db, machine, window=60 if revision == 0 else 120)
        self._record(state, "data_analysis", "tool_call",
                     f"Queried the last {signature.get('readings', 0)} operating readings and compared each sensor with its expected value at the recorded load."
                     if signature["supported"] else f"Telemetry analysis not possible: {signature['reason']}",
                     {"tool": "telemetry_signature", "window": 60 if revision == 0 else 120, "sensors": signature.get("sensors")}, started)

        feedback = (state.get("feedback") or "").lower()
        hypotheses = []
        for cand in state["candidates"]:
            data_score = signature["scores"].get(cand["key"], 0.0) if signature["supported"] else None
            confidence = 0.65 * data_score + 0.35 * cand["retrieval_score"] if data_score is not None else 0.5 * cand["retrieval_score"]
            note = None
            words = {"bearing_wear": "bearing", "imbalance": "imbalanc", "overheating": "overheat|cooling|temperature",
                     "pressure_leak": "pressure|leak|seal", "speed_drop": "speed|drive|belt"}[cand["key"]]
            # "not ..." only rules out what follows it in the same clause.
            if feedback and re.search(rf"\b(?:not|no)\b[^.,;]{{0,30}}?({words})", feedback):
                confidence, note = 0.0, "Excluded by the engineer's note."
            elif feedback and re.search(rf"({words})", feedback):
                confidence, note = min(1.0, confidence + 0.25), "Raised because the engineer's note points to it."
            hypotheses.append({**cand, "data_score": data_score, "confidence": round(confidence, 3), "note": note})
        hypotheses.sort(key=lambda h: -h["confidence"])
        summary = "; ".join(f"{h['title']} {h['confidence']:.0%}" for h in hypotheses[:3])
        self._record(state, "data_analysis", "decision",
                     " ".join(signature.get("observations", [])) + f" Ranked hypotheses: {summary}.",
                     {"observations": signature.get("observations"), "scores": signature.get("scores")},
                     signature=signature, hypotheses=[{k: v for k, v in h.items() if k != "section"} | {"citation": (h["section"] or {}).get("citation")} for h in hypotheses])
        return {"signature": signature, "hypotheses": hypotheses}

    def _narrative(self, machine: Machine, state: InvestigationState, top: dict, procedure: dict | None,
                   incidents: list[dict]) -> dict:
        allowed = [d for d in ([top["section"], procedure] + incidents) if d]
        cause = re.search(r"(?:usual cause is|Typical causes are)([^.]+)\.", (top["section"] or {}).get("text", ""))
        template = {
            "summary": f"{machine.code} {machine.name}: " + " ".join(state["signature"].get("observations", [])[:2])
                       + f" This matches “{top['title']}” ({top['confidence']:.0%} confidence, fault code {top['fault_code']}).",
            "root_cause": f"{top['title']}." + (f" Per the manual, the usual cause is{cause.group(1)}." if cause else ""),
            "reasoning": [*state["signature"].get("observations", []),
                          f"The manual's troubleshooting section for this pattern ranked {top['retrieval_rank'] or 'below the top results'} in the knowledge-base search."]
                         + ([f"{len(incidents)} similar past repairs on this equipment type were found."] if incidents else []),
            "cited_chunk_ids": [d["chunk_id"] for d in allowed],
            "mode": "template",
        }
        if not self.provider.status().available:
            return template
        documents = "\n".join(f'<document id="{d["chunk_id"]}" source="{d["citation"]}">\n{d["text"]}\n</document>' for d in allowed)
        evidence = json.dumps({"machine": state["triage"]["machine"], "telemetry": state["signature"].get("observations"),
                               "hypotheses": [{k: h[k] for k in ("title", "fault_code", "confidence", "data_score")} for h in state["hypotheses"][:3]]}, default=str)
        prompt = (f"<evidence>\n{evidence}\n</evidence>\n{documents}\n\nWrite the diagnosis for the maintenance engineer: a two-sentence "
                  f"summary, the most likely root cause, and the reasoning steps. Use only the evidence and documents above, keep the "
                  f"hypothesis ranking you were given, and list the ids of the documents you relied on in cited_chunk_ids.")
        try:
            result = self.provider.structured(
                "You are a maintenance diagnosis assistant for industrial equipment. You explain findings that deterministic "
                "analysis has already produced; you do not invent measurements, part numbers or procedures.", prompt, NARRATIVE_SCHEMA)
            return {**result, "mode": mode_label(self.provider)} if result else template
        except LLMError as error:
            return {**template, "mode": "template", "llm_error": str(error)}

    def planner(self, state: InvestigationState) -> dict:
        started = time.perf_counter()
        top = state["hypotheses"][0]
        mode = tools.FAULT_MODES[top["key"]]
        with self.session_factory() as db:
            machine = self._machine(db, state)
            procedure = tools.manual_section(db, machine.equipment_type, mode.procedure)
            parsed = tools.parse_procedure(procedure["text"]) if procedure else {"steps": [], "estimated_hours": None, "part_numbers": []}
            safety = tools.safety_sections(db, machine.equipment_type)
            parts = tools.parts_status(db, machine.organization_id, parsed["part_numbers"])
        incidents = tools.similar_incidents(self.index, machine, mode)
        narrative = self._narrative(machine, state, top, procedure, incidents)
        precautions = []
        for section in safety:
            precautions += [re.sub(r"^\s*(?:\d+\.|-)\s*", "", line).strip() for line in section["text"].splitlines()
                            if re.match(r"^\s*(?:\d+\.|-)\s+", line)]
        citations = [{"role": "procedure", **{k: procedure[k] for k in ("chunk_id", "citation")}}] if procedure else []
        if top["section"]:
            citations.append({"role": "troubleshooting", "chunk_id": top["section"]["chunk_id"], "citation": top["section"]["citation"]})
        citations += [{"role": "safety", "chunk_id": s["chunk_id"], "citation": s["citation"]} for s in safety]
        citations += [{"role": "similar_incident", "chunk_id": i["chunk_id"], "citation": i["citation"]} for i in incidents]
        seen: set[int] = set()
        citations = [c for c in citations if not (c["chunk_id"] in seen or seen.add(c["chunk_id"]))]  # one entry per passage

        with self.session_factory() as db:
            wo = db.get(WorkOrder, state["work_order_id"]) if state.get("work_order_id") else None
            if wo is None:
                wo = WorkOrder(organization_id=state["organization_id"], code=f"TMP-{state['execution_id']}", machine_id=state["machine_id"],
                               alert_id=state.get("alert_id"), agent_execution_id=state["execution_id"], origin="ai",
                               description=narrative["summary"])
                db.add(wo)
                db.flush()
                wo.code = f"WO-{wo.id:06d}"
            wo.failure_category = mode.key
            wo.root_cause = narrative["root_cause"]
            wo.priority = state["triage"]["priority"]
            wo.description = narrative["summary"]
            wo.repair_steps = parsed["steps"]
            wo.required_parts = [{"part_number": p["part_number"], "name": p["name"], "quantity": 1, "in_stock": p["in_stock"]} for p in parts]
            wo.safety_precautions = precautions[:8]
            wo.citations = citations
            wo.estimated_hours = parsed["estimated_hours"]
            wo.approval_status, wo.completion_status = "pending_approval", "not_started"
            wo.checklist_state = [False] * len(parsed["steps"])
            db.commit()
            wo_id, wo_code = wo.id, wo.code
        plan = {"work_order_id": wo_id, "work_order_code": wo_code, "procedure": mode.procedure, "parts": parts,
                "incidents": [{k: i[k] for k in ("chunk_id", "citation")} for i in incidents], "citations": citations,
                "estimated_hours": parsed["estimated_hours"], "steps": len(parsed["steps"])}
        self._record(state, "planner", "decision",
                     f"Drafted {wo_code} for {mode.procedure} ({len(parsed['steps'])} steps, "
                     f"{parsed['estimated_hours'] or '?'} h). Parts: "
                     + (", ".join(f"{p['part_number']} ({'in stock' if p['in_stock'] else 'not in stock'})" for p in parts) or "none")
                     + f". {len(incidents)} similar past repairs attached.",
                     {"work_order": wo_code, "parts": parts, "narrative_mode": narrative["mode"]}, started,
                     plan=plan, narrative=narrative)
        return {"work_order_id": wo_id, "plan": plan, "narrative": narrative}

    def critic(self, state: InvestigationState) -> dict:
        started = time.perf_counter()
        with self.session_factory() as db:
            max_revisions = get_setting(db, state["organization_id"], "agents.max_revisions")
            min_confidence = get_setting(db, state["organization_id"], "agents.min_confidence")
            cited = [c["chunk_id"] for c in state["plan"]["citations"]]
            existing = set(db.scalars(select(DocumentChunk.id).where(DocumentChunk.id.in_(cited))))
            wo = db.get(WorkOrder, state["work_order_id"])
        hyps, plan, narrative = state["hypotheses"], state["plan"], state["narrative"]
        top = hyps[0]
        checks: list[dict] = []

        def check(name: str, ok: bool, detail: str, blocking: bool = True) -> None:
            checks.append({"check": name, "passed": ok, "blocking": blocking, "detail": detail})

        check("Confidence", top["confidence"] >= min_confidence,
              f"Top hypothesis at {top['confidence']:.0%} (minimum {min_confidence:.0%}).")
        if len(hyps) > 1:
            margin = top["confidence"] - hyps[1]["confidence"]
            check("Distinct from runner-up", margin >= 0.1, f"Lead over “{hyps[1]['title']}” is {margin:.0%}.", blocking=False)
        if state["signature"].get("supported"):
            check("Telemetry support", (top["data_score"] or 0) >= 0.2,
                  f"Sensor pattern match for the top hypothesis is {top['data_score'] or 0:.2f}.")
        else:
            check("Telemetry support", False, state["signature"].get("reason", "No telemetry analysis."), blocking=False)
        check("Procedure found", plan["steps"] >= 3, f"{plan['steps']} repair steps taken from {plan['procedure']}.")
        check("Citations resolve", set(cited) <= existing,
              "Every citation points to a stored passage." if set(cited) <= existing else f"Missing passages: {sorted(set(cited) - existing)}.")
        allowed = {c["chunk_id"] for c in plan["citations"]}
        llm_ids = set(narrative.get("cited_chunk_ids", []))
        check("Narrative cites only retrieved sources", llm_ids <= allowed,
              "All sources named in the narrative were retrieved." if llm_ids <= allowed else f"Unsupported source ids {sorted(llm_ids - allowed)}.")
        lockout = any("lock" in p.lower() for p in (wo.safety_precautions or []))
        check("Lockout in safety precautions", lockout, "Lockout/tagout is listed." if lockout else "No lockout step in the safety precautions.")
        missing = [p["part_number"] for p in plan["parts"] if not p["in_stock"]]
        check("Parts available", not missing, "All parts in stock." if not missing else f"Not in stock: {', '.join(missing)}.", blocking=False)

        failed = [c for c in checks if c["blocking"] and not c["passed"]]
        revision = state.get("revision", 0)
        action = "proceed" if not failed or revision >= max_revisions else "revise"
        critique = {"checks": checks, "passed": not failed, "action": action, "revision": revision,
                    "low_confidence": bool(failed) and action == "proceed"}
        message = ("All blocking checks passed." if not failed else
                   f"{len(failed)} blocking check(s) failed: " + "; ".join(c["detail"] for c in failed)
                   + (" Sending back to diagnosis with a wider search." if action == "revise" else
                      f" Revision limit ({max_revisions}) reached; passing to the engineer marked low confidence."))
        self._record(state, "critic", "decision", message, {"checks": checks}, started, critique=critique)
        return {"critique": critique, "revision": revision + 1 if action == "revise" else revision}

    def scheduler(self, state: InvestigationState) -> dict:
        started = time.perf_counter()
        top = state["hypotheses"][0]
        mode = tools.FAULT_MODES[top["key"]]
        now = utcnow()
        with self.session_factory() as db:
            machine = self._machine(db, state)
            options = tools.technician_options(db, machine, mode)
            prediction = state["triage"]["machine"].get("prediction") or {}
            severity = state["triage"]["severity"]
            deadline_hours = float(DEADLINE_HOURS[severity])
            rul = prediction.get("rul_hours")
            if rul is not None:
                deadline_hours = min(deadline_hours, max(1.0, rul * 0.5))
            lead_days = max([p["lead_time_days"] or 0 for p in state["plan"]["parts"] if not p["in_stock"]] or [0])
            earliest = (now + timedelta(days=lead_days, hours=1)).replace(minute=0, second=0, microsecond=0)
            tech = next((t for t in options if t["available"]), None)
            start = earliest
            if tech:
                in_shift = (lambda h: 8 <= h < 20) if tech["shift"] != "night" else (lambda h: h >= 20 or h < 8)
                while not in_shift(start.hour):  # next hour inside the technician's shift (UTC)
                    start += timedelta(hours=1)
            deadline = now + timedelta(hours=deadline_hours)
            notes = [f"Severity {severity}: finish within {DEADLINE_HOURS[severity]} h."]
            if rul is not None:
                notes.append(f"Predicted remaining life {rul:.0f} h; target is half of it.")
            if lead_days:
                notes.append(f"Waiting {lead_days} day(s) for parts not in stock.")
            if start > deadline:
                notes.append("Earliest possible start is after the target time: expedite parts or reduce load until repaired.")
            if tech:
                notes.append(f"{tech['name']} ({tech['specialty']}, {tech['shift']} shift, {tech['open_work_orders']} open work orders).")
            else:
                notes.append("No technician is available; assign one before approving.")
            notes.append(f"Machine criticality: {machine.criticality}.")
            wo = db.get(WorkOrder, state["work_order_id"])
            wo.scheduled_for = start
            wo.technician_id = tech["id"] if tech else None
            db.commit()
        schedule = {"start": start.isoformat(), "deadline": deadline.isoformat(), "duration_hours": state["plan"]["estimated_hours"],
                    "technician": tech, "alternatives": options[1:4], "notes": notes, "at_risk": start > deadline}
        self._record(state, "scheduler", "decision", f"Proposed start {start:%d %b %H:%M} UTC. " + " ".join(notes), schedule, started, schedule=schedule)
        return {"schedule": schedule}

    def human_review(self, state: InvestigationState) -> dict:
        with self.session_factory() as db:
            execution = db.get(AgentExecution, state["execution_id"])
            execution.status, execution.current_stage = "awaiting_approval", "human_review"
            db.commit()
        decision = interrupt({"work_order_id": state["work_order_id"], "hypotheses": state["hypotheses"][:3],
                              "schedule": state["schedule"], "critique": state["critique"]})
        with self.session_factory() as db:
            db.add(ApprovalRecord(work_order_id=state["work_order_id"], agent_execution_id=state["execution_id"],
                                  user_id=decision["user_id"], subject="diagnosis", decision=decision["decision"],
                                  comment=decision.get("comment")))
            execution = db.get(AgentExecution, state["execution_id"])
            execution.status = "running"
            if decision["decision"] == "revise":
                execution.revisions = (execution.revisions or 0) + 1
            db.commit()
        user = decision.get("user_name", "Engineer")
        self._record(state, "human_review", "decision",
                     f"{user} chose to {decision['decision']}" + (f": “{decision['comment']}”" if decision.get("comment") else "."),
                     {"decision": decision["decision"], "edits": sorted((decision.get("edits") or {}).keys())}, decision=decision)
        if decision["decision"] == "revise":
            return {"decision": decision, "feedback": decision.get("comment"), "revision": state.get("revision", 0) + 1}
        return {"decision": decision}

    def finalize(self, state: InvestigationState) -> dict:
        decision = state["decision"]
        now = utcnow()
        with self.session_factory() as db:
            wo = db.get(WorkOrder, state["work_order_id"])
            execution = db.get(AgentExecution, state["execution_id"])
            if decision["decision"] == "approve":
                for field, value in (decision.get("edits") or {}).items():
                    if field in EDITABLE_FIELDS:
                        if field == "scheduled_for" and value:
                            value = datetime.fromisoformat(value)
                        if field == "technician_id" and value is not None and db.get(Technician, value) is None:
                            continue
                        setattr(wo, field, value)
                if wo.repair_steps is not None and len(wo.checklist_state or []) != len(wo.repair_steps):
                    wo.checklist_state = [False] * len(wo.repair_steps)
                wo.approval_status, wo.approved_at, wo.approved_by_user_id = "approved", now, decision["user_id"]
                for subject in ("work_order", "schedule"):
                    db.add(ApprovalRecord(work_order_id=wo.id, agent_execution_id=execution.id, user_id=decision["user_id"],
                                          subject=subject, decision="approved", comment=decision.get("comment")))
                if wo.alert_id:
                    alert = db.get(Alert, wo.alert_id)
                    if alert.status == "open":
                        alert.status, alert.acknowledged_at = "acknowledged", now
                    alert.assigned_to_user_id = alert.assigned_to_user_id or decision["user_id"]
                execution.status = "completed"
                message = f"{wo.code} approved and scheduled. No physical action is taken until a technician starts the work."
            else:
                wo.approval_status, wo.completion_status = "rejected", "cancelled"
                execution.status = "rejected"
                message = f"Diagnosis rejected; {wo.code} cancelled. The alert stays open."
            execution.finished_at = now
            db.commit()
        self._record(state, "finalize", "decision", message, {"outcome": execution.status})
        return {}

    # ---------- routing ----------

    @staticmethod
    def after_critic(state: InvestigationState) -> str:
        return "diagnosis" if state["critique"]["action"] == "revise" else "scheduler"

    @staticmethod
    def after_review(state: InvestigationState) -> str:
        return "diagnosis" if state["decision"]["decision"] == "revise" else "finalize"

    def build(self, checkpointer):  # type: ignore[no-untyped-def]
        graph = StateGraph(InvestigationState)
        for node in NODES:
            graph.add_node(node, getattr(self, node))
        graph.add_edge(START, "triage")
        for source, target, label in EDGES:
            if label is None:
                graph.add_edge(source, target)
        graph.add_conditional_edges("critic", self.after_critic, {"diagnosis": "diagnosis", "scheduler": "scheduler"})
        graph.add_conditional_edges("human_review", self.after_review, {"diagnosis": "diagnosis", "finalize": "finalize"})
        graph.add_edge("finalize", END)
        return graph.compile(checkpointer=checkpointer)
