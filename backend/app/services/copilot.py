"""Maintenance copilot: answers questions from machine data, model outputs, retrieved
documents and maintenance history, with numbered citations.

The context is always gathered deterministically first. With a language model configured
the answer is written by the model from that context; in demo mode the same context is
rendered as a structured answer. Either way the evidence shown is the evidence used.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents import tools
from app.agents.llm import LLMError, LLMProvider, mode_label
from app.core.security import Role
from app.database.session import utcnow
from app.models import AgentExecution, Alert, CopilotMessage, Machine, User
from app.rag.index import KnowledgeIndex
from app.services.machines import equipment_label
from app.services.ml import risk_ranking
from app.telemetry.profiles import EquipmentType

MACHINE_CODE = re.compile(r"\b([A-Za-z])-?(\d{3})\b")
OPERATOR_ROLES = {Role.ADMIN.value, Role.OPS_MANAGER.value, Role.ENGINEER.value}
HISTORY_TURNS = 6

SYSTEM_PROMPT = (
    "You are the maintenance copilot of an industrial predictive-maintenance platform. Answer the engineer's question "
    "using only the context provided: machine data, model predictions and their SHAP drivers, alerts, investigations, "
    "maintenance history and numbered knowledge-base sources. Cite sources with their number in square brackets, like [2]. "
    "If the context does not answer the question, say what is missing instead of guessing. Never invent readings, part "
    "numbers, procedures or limits. State that predictions are estimates. Keep answers short and practical; use short "
    "paragraphs or bullet lists."
)


def _mentioned_machines(db: Session, organization_id: int, text: str) -> list[Machine]:
    codes = {f"{letter.upper()}-{digits}" for letter, digits in MACHINE_CODE.findall(text)}
    if not codes:
        return []
    return list(db.scalars(select(Machine).where(Machine.organization_id == organization_id, Machine.code.in_(codes))))


def _horizon_hours(text: str) -> float | None:
    match = re.search(r"(?:next|within)\s+(\d+)\s*(hour|hr|h|day|d)", text.lower())
    if not match:
        return None
    return float(match.group(1)) * (24 if match.group(2).startswith("d") else 1)


def gather_context(db: Session, index: KnowledgeIndex, user: User, question: str) -> dict:
    lower = question.lower()
    machines = _mentioned_machines(db, user.organization_id, question)
    context: dict = {"machines": [], "fleet_risk": None, "sources": [], "intent": "question"}

    if re.search(r"\b(generate|create|draft|raise|open)\b.*\bwork ?order\b", lower):
        context["intent"] = "create_work_order"
    elif re.search(r"\b(similar|historical|past|previous)\b.*\b(failure|failures|repair|repairs|incident)", lower):
        context["intent"] = "similar_failures"
    elif re.search(r"\b(risk|at risk|likely to fail|which machines)\b", lower) or _horizon_hours(lower):
        context["intent"] = "fleet_risk"

    for machine in machines[:3]:
        info = tools.machine_context(db, machine)
        info["telemetry"] = tools.telemetry_signature(db, machine) if machine.equipment_type != EquipmentType.TURBOFAN.value else {
            "supported": False, "reason": "Benchmark replay engine."}
        info["open_alerts"] = [
            {"id": a.id, "title": a.title, "severity": a.severity, "status": a.status, "raised": a.created_at.isoformat(),
             "description": (a.evidence or {}).get("description")}
            for a in db.scalars(select(Alert).where(Alert.machine_id == machine.id, Alert.status.in_(("open", "acknowledged")))
                                .order_by(Alert.created_at.desc()).limit(3))
        ]
        latest = db.scalar(select(AgentExecution).where(AgentExecution.machine_id == machine.id).order_by(AgentExecution.id.desc()).limit(1))
        if latest and latest.diagnosis:
            top = (latest.diagnosis.get("hypotheses") or [{}])[0]
            info["investigation"] = {"id": latest.id, "status": latest.status, "top_hypothesis": top.get("title"),
                                     "confidence": top.get("confidence"), "summary": (latest.diagnosis.get("narrative") or {}).get("summary")}
        context["machines"].append(info)

    if context["intent"] == "fleet_risk":
        horizon = _horizon_hours(lower) or 48
        rows = risk_ranking(db, user.organization_id)
        context["fleet_risk"] = {
            "horizon_hours": horizon,
            "at_risk": [r.model_dump(mode="json") for r in rows if (r.rul_hours is not None and r.rul_hours <= horizon)
                        or (r.failure_probability or 0) >= 0.4][:10],
            "machines_scored": len(rows),
        }
        stale = utcnow() - timedelta(hours=6)
        context["fleet_risk"]["stale_scores"] = sum(
            1 for r in rows if r.scored_at < stale)

    query = question
    filters: dict = {}
    if len(machines) == 1:
        filters["equipment_type"] = machines[0].equipment_type
        query = f"{equipment_label(machines[0].equipment_type)} {question}"
    if context["intent"] == "similar_failures":
        filters["doc_type"] = "repair_record"
    if context["intent"] != "fleet_risk":
        hits = tools.retrieve(index, query, top_k=5, **filters)
        context["sources"] = [
            {"n": i, "chunk_id": h["chunk_id"], "citation": h["citation"], "doc_type": h["doc_type"], "text": h["text"],
             "relevance": h["scores"].get("rerank")}
            for i, h in enumerate(hits, 1)
        ]
    return context


def _fmt_sigma(value: float) -> str:
    return f"{value:+.1f}σ"


def render_demo_answer(question: str, context: dict) -> str:
    """Structured answer assembled from the context only (no language model)."""
    lines: list[str] = []
    for m in context["machines"]:
        lines.append(f"**{m['code']} {m['name']}** ({m['equipment_label']}, {m['status']}, {m['criticality']} criticality)")
        telemetry = m.get("telemetry") or {}
        if telemetry.get("supported"):
            lines += [f"- {obs}" for obs in telemetry["observations"]]
        pred = m.get("prediction")
        if pred:
            lines.append(f"- Model estimate ({pred['model']}): remaining life {pred['rul_hours']:.0f} h, failure probability "
                         f"{(pred['failure_probability'] or 0):.0%}.")
            if m.get("shap"):
                lines.append("- Largest drivers of that estimate: " + ", ".join(f"{c['label']} ({c['shap']:+.1f})" for c in m["shap"][:3]) + ".")
        for alert in m.get("open_alerts", []):
            lines.append(f"- Open alert: {alert['title']} ({alert['severity']}). {alert.get('description') or ''}".rstrip())
        inv = m.get("investigation")
        if inv and inv.get("top_hypothesis"):
            lines.append(f"- Investigation #{inv['id']} ({inv['status'].replace('_', ' ')}): most likely “{inv['top_hypothesis']}” "
                         f"at {(inv['confidence'] or 0):.0%} confidence.")
        if not telemetry.get("supported") and not pred and not m.get("open_alerts"):
            lines.append("- No abnormal readings, predictions or open alerts for this machine.")
        lines.append("")
    risk = context.get("fleet_risk")
    if risk:
        if risk["at_risk"]:
            lines.append(f"**Machines at risk in the next {risk['horizon_hours']:.0f} hours** (model estimates):")
            for r in risk["at_risk"]:
                lines.append(f"- {r['machine_code']} {r['machine_name']}: remaining life {r['rul_hours']:.0f} h, "
                             f"failure probability {(r['failure_probability'] or 0):.0%} ({r['risk_level']}).")
        else:
            lines.append(f"No scored machine is predicted to fail within {risk['horizon_hours']:.0f} hours "
                         f"({risk['machines_scored']} machines scored).")
        if risk["stale_scores"]:
            lines.append(f"{risk['stale_scores']} of these scores are more than 6 hours old.")
        lines.append("")
    if context["sources"]:
        lines.append("**From the knowledge base**")
        for s in context["sources"][:4]:
            excerpt = re.sub(r"\s+", " ", s["text"])[:260].rstrip()
            lines.append(f"- {excerpt}{'…' if len(s['text']) > 260 else ''} [{s['n']}]")
    if not lines:
        lines.append("I could not find data or documents that answer this. Try naming a machine (for example P-104) or a symptom.")
    lines.append("")
    lines.append("_Demo mode: assembled from the data and sources listed, without a language model._")
    return "\n".join(lines).strip()


def _context_prompt(context: dict) -> str:
    import json

    sources = "\n".join(f'<document n="{s["n"]}" source="{s["citation"]}">\n{s["text"]}\n</document>' for s in context["sources"])
    evidence = {k: v for k, v in context.items() if k not in ("sources",)}
    return f"<evidence>\n{json.dumps(evidence, default=str)}\n</evidence>\n{sources}"


def answer(db: Session, index: KnowledgeIndex, provider: LLMProvider, user: User, question: str,
           conversation_id: str | None, start_investigation=None) -> Iterator[dict]:  # type: ignore[no-untyped-def]
    conversation_id = conversation_id or str(uuid.uuid4())
    history = list(db.scalars(
        select(CopilotMessage).where(CopilotMessage.conversation_id == conversation_id, CopilotMessage.user_id == user.id)
        .order_by(CopilotMessage.id.desc()).limit(HISTORY_TURNS)
    ))[::-1]
    db.add(CopilotMessage(organization_id=user.organization_id, user_id=user.id, conversation_id=conversation_id,
                          role="user", content=question))
    db.commit()

    context = gather_context(db, index, user, question)
    mode = mode_label(provider)
    yield {"type": "meta", "conversation_id": conversation_id, "mode": mode, "intent": context["intent"],
           "machines": [m["code"] for m in context["machines"]]}

    action_text = ""
    if context["intent"] == "create_work_order":
        if not context["machines"]:
            action_text = "Name the machine to investigate, for example “Generate a work order for C-102”.\n\n"
        elif user.role not in OPERATOR_ROLES:
            action_text = "Your role can read investigations but not start them.\n\n"
        elif start_investigation is not None:
            machine = context["machines"][0]
            try:
                execution_id = start_investigation(db.scalar(select(Machine.id).where(Machine.organization_id == user.organization_id,
                                                                                      Machine.code == machine["code"])))
                action_text = (f"Started investigation #{execution_id} for {machine['code']}. The agents will diagnose the fault, draft a "
                               f"work order and propose a schedule; it will wait for an engineer's approval in the Agent Control Center.\n\n")
                yield {"type": "action", "kind": "investigation_started", "execution_id": execution_id, "machine": machine["code"]}
            except Exception as error:  # noqa: BLE001 - surface the reason to the user
                action_text = f"Could not start an investigation: {getattr(error, 'message', str(error))}\n\n"
    if action_text:
        yield {"type": "delta", "text": action_text}

    text = ""
    if provider.status().available:
        messages = [{"role": m.role, "content": m.content} for m in history if m.role in ("user", "assistant")]
        messages.append({"role": "user", "content": f"{_context_prompt(context)}\n\nQuestion: {question}"})
        try:
            for chunk in provider.stream_answer(SYSTEM_PROMPT, messages):
                text += chunk
                yield {"type": "delta", "text": chunk}
        except LLMError as error:
            mode = "demo"
            fallback = f"\n\n_The language model was unavailable ({error}); showing the evidence instead._\n\n" + render_demo_answer(question, context)
            text += fallback
            yield {"type": "delta", "text": fallback}
    else:
        text = render_demo_answer(question, context)
        for piece in re.split(r"(?<=\n)", text):  # stream line by line so the UI behaves the same in both modes
            yield {"type": "delta", "text": piece}

    citations = [{k: s[k] for k in ("n", "chunk_id", "citation", "doc_type", "relevance")} | {"excerpt": s["text"][:400]} for s in context["sources"]]
    yield {"type": "citations", "items": citations}
    message = CopilotMessage(organization_id=user.organization_id, user_id=user.id, conversation_id=conversation_id,
                             role="assistant", content=action_text + text, citations=citations, llm_mode=mode,
                             context={"intent": context["intent"], "machines": [m["code"] for m in context["machines"]]})
    db.add(message)
    db.commit()
    yield {"type": "done", "message_id": message.id}


def conversations(db: Session, user: User) -> list[dict]:
    rows = db.execute(
        select(CopilotMessage.conversation_id, func.min(CopilotMessage.id), func.max(CopilotMessage.created_at), func.count())
        .where(CopilotMessage.user_id == user.id).group_by(CopilotMessage.conversation_id)
        .order_by(func.max(CopilotMessage.created_at).desc()).limit(30)
    ).all()
    firsts = {m.id: m.content for m in db.scalars(select(CopilotMessage).where(CopilotMessage.id.in_([r[1] for r in rows])))}
    return [{"conversation_id": cid, "title": firsts.get(first_id, "")[:80], "updated_at": updated, "messages": count}
            for cid, first_id, updated, count in rows]

