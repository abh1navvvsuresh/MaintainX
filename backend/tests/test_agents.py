"""Agent workflow, alerts, copilot and settings.

The workflow runs for real (LangGraph, in-memory checkpoints) against telemetry produced
by the simulator and a keyword-only knowledge index, with the demo language provider. The
Claude provider is tested against a fake client so no billed request is ever made.
"""

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

pytest.importorskip("langgraph", reason="install requirements-agents.txt to run agent tests")
pytest.importorskip("rank_bm25")
pytest.importorskip("pdfplumber")

from app.agents.llm import FALLBACK_BETA, ClaudeProvider, DemoProvider, LLMError  # noqa: E402
from app.agents.service import (  # noqa: E402
    AgentService,
    get_agent_service,  # noqa: E402
    memory_checkpointer,
    set_agent_service,
)
from app.agents.tools import parse_procedure, telemetry_signature  # noqa: E402
from app.database.session import utcnow  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    AgentExecution,
    AgentMessage,
    Alert,
    ApprovalRecord,
    AppSetting,
    CopilotMessage,
    Machine,
    SensorReading,
    WorkOrder,
)
from app.rag.index import get_index  # noqa: E402
from app.services import knowledge as knowledge_service  # noqa: E402
from app.telemetry.features import residuals  # noqa: E402
from app.telemetry.simulator import MachineSim, Simulator  # noqa: E402
from tests.conftest import login  # noqa: E402
from tests.test_knowledge import KeywordOnlyIndex  # noqa: E402

API = "/api/v1"


@pytest.fixture(scope="module")
def corpus_index(session_factory, tmp_path_factory):
    """Keyword index over the demo corpus, shared by the module."""
    root = tmp_path_factory.mktemp("kb")
    knowledge_service.CORPUS_DIR, knowledge_service.RECORDS_DIR = root / "corpus", root / "records"
    index = KeywordOnlyIndex(session_factory, ":memory:")
    with session_factory() as db:
        org_id = db.scalar(select(Machine.organization_id).limit(1))
        knowledge_service.load_demo_corpus(db, index, org_id)
        db.commit()
    yield index
    with session_factory() as db:
        from app.models import Document

        for document in db.scalars(select(Document)).all():
            db.delete(document)
        db.commit()


@pytest.fixture()
def agents(session_factory, corpus_index, db):
    service = AgentService(session_factory, corpus_index, DemoProvider(), memory_checkpointer(), workers=1)
    set_agent_service(service)
    app.dependency_overrides[get_agent_service] = lambda: service
    app.dependency_overrides[get_index] = lambda: corpus_index
    yield service
    service.shutdown()
    set_agent_service(None)
    for model in (ApprovalRecord, AgentMessage, WorkOrder, AgentExecution, Alert, CopilotMessage, AppSetting):
        db.execute(model.__table__.delete())
    db.execute(SensorReading.__table__.delete().where(SensorReading.source == "test-injected"))
    db.commit()


def inject(db, code: str, fault: str, severity: float = 1.0, warmup: int = 50, steps: int = 140) -> tuple[Machine, Alert]:
    """Simulate a fault on a real machine, store the readings as its latest telemetry and
    raise the alert the runtime would raise."""
    machine = db.scalar(select(Machine).where(Machine.code == code))
    sim_machine = MachineSim(code, machine.equipment_type, "running", machine_id=machine.id)
    sim = Simulator([sim_machine], seed=5)
    now = utcnow()
    last = None
    for i in range(warmup + steps):
        if i == warmup:
            sim.inject_fault(code, fault, severity)
        reading = sim.step()[0]
        if reading.stopped:
            break
        last = reading.as_dict()
        db.add(SensorReading(machine_id=machine.id, ts=now - timedelta(seconds=warmup + steps - i), source="test-injected",
                             **{k: last[k] for k in ("temperature_c", "vibration_mm_s", "pressure_bar", "speed_rpm", "load_pct")}))
    z = residuals(machine.equipment_type, last)
    alert = Alert(organization_id=machine.organization_id, machine_id=machine.id, category="excessive_vibration", severity="high",
                  status="open", title=f"Fault on {code}", evidence={"origin": "test", "data_source": "simulated",
                                                                    "description": "abnormal readings", "residual_sigma": z})
    db.add(alert)
    db.commit()
    return machine, alert


def run(agents: AgentService, db, machine: Machine, alert: Alert | None) -> AgentExecution:
    execution_id, future = agents.start(machine.organization_id, machine.id, alert_id=alert.id if alert else None,
                                        trigger="alert" if alert else "manual")
    assert future.result(timeout=120) == "awaiting_approval"
    db.expire_all()
    return db.get(AgentExecution, execution_id)


# ---------- tools ----------

def test_procedure_parsing_extracts_steps_hours_and_parts():
    text = ("Estimated duration 6 hours with two technicians. Required part: BRG-6312; consumable: EP2 bearing grease (GRS-EP2).\n\n"
            "1. Isolate and lock out the machine following site procedure SP-01.\n2. Remove guards.\n3. Fit BRG-6312.")
    parsed = parse_procedure(text)
    assert parsed["estimated_hours"] == 6 and len(parsed["steps"]) == 3
    pdf_style = ("Estimated duration 2 hours.\n1 Isolate the machine.\n2 Heat the bearing to 80 to 100 C and slide it\n"
                 "on to the shoulder.\n3 Run for 30 minutes.")
    assert parse_procedure(pdf_style)["steps"][1] == "Heat the bearing to 80 to 100 C and slide it on to the shoulder."
    assert parsed["part_numbers"] == ["BRG-6312", "GRS-EP2"]  # SP-01 is a procedure, not a part


def test_telemetry_signature_identifies_each_fault_pattern(db, agents):
    expected = {"bearing_wear": "P-101", "imbalance": "F-302", "overheating": "M-201", "pressure_leak": "C-103", "speed_drop": "G-402"}
    for fault, code in expected.items():
        machine, _ = inject(db, code, fault, steps=140 if fault == "bearing_wear" else 40)
        scores = telemetry_signature(db, machine)["scores"]
        assert max(scores, key=scores.get) == fault, (fault, scores)


# ---------- workflow ----------

def test_bearing_fault_investigation_end_to_end(db, agents):
    machine, alert = inject(db, "P-101", "bearing_wear")
    execution = run(agents, db, machine, alert)

    assert execution.llm_mode == "demo" and execution.current_stage == "human_review"
    diagnosis = execution.diagnosis
    assert diagnosis["hypotheses"][0]["key"] == "bearing_wear" and diagnosis["hypotheses"][0]["fault_code"] == "P-BRG-01"
    assert diagnosis["critique"]["passed"] and not diagnosis["critique"]["low_confidence"]
    agents_seen = [m.agent for m in db.scalars(select(AgentMessage).where(AgentMessage.execution_id == execution.id))]
    assert ["triage", "diagnosis", "data_analysis", "planner", "critic", "scheduler"] == list(dict.fromkeys(agents_seen))

    wo = db.scalar(select(WorkOrder).where(WorkOrder.agent_execution_id == execution.id))
    assert wo.origin == "ai" and wo.approval_status == "pending_approval" and wo.code.startswith("WO-")
    assert len(wo.repair_steps) >= 8 and "induction heater" in " ".join(wo.repair_steps)  # MP-01 from the pump manual (PDF)
    assert wo.required_parts[0]["part_number"] == "BRG-6312" and wo.estimated_hours == 6
    assert any("lock" in p.lower() for p in wo.safety_precautions)
    assert {c["role"] for c in wo.citations} >= {"procedure", "troubleshooting", "safety"}
    assert wo.scheduled_for is not None and wo.technician_id is not None

    from app.models import User

    engineer = db.scalar(select(User).where(User.email == "engineer@meridian.example"))
    new_time = (utcnow() + timedelta(days=1)).replace(microsecond=0).isoformat()
    assert agents.review(execution.id, machine.organization_id, engineer, "approve", "Looks right",
                         {"priority": "high", "scheduled_for": new_time, "status": "ignored"}).result(timeout=60) == "completed"
    db.expire_all()
    wo = db.get(WorkOrder, wo.id)
    assert wo.approval_status == "approved" and wo.priority == "high" and wo.approved_by_user_id == engineer.id
    assert wo.scheduled_for.isoformat().startswith(new_time[:16])
    assert db.get(Alert, alert.id).status == "acknowledged"
    subjects = sorted(a.subject for a in db.scalars(select(ApprovalRecord).where(ApprovalRecord.agent_execution_id == execution.id)))
    assert subjects == ["diagnosis", "schedule", "work_order"]
    assert db.get(AgentExecution, execution.id).status == "completed"


def test_engineer_can_redirect_the_diagnosis_then_reject(db, agents):
    from app.models import User

    engineer = db.scalar(select(User).where(User.email == "engineer@meridian.example"))
    machine, alert = inject(db, "C-103", "pressure_leak", steps=40)
    execution = run(agents, db, machine, alert)
    assert execution.diagnosis["hypotheses"][0]["key"] == "pressure_leak"

    status = agents.review(execution.id, machine.organization_id, engineer, "revise",
                           "Not a pressure problem, check the drive").result(timeout=120)
    assert status == "awaiting_approval"
    db.expire_all()
    execution = db.get(AgentExecution, execution.id)
    hypotheses = {h["key"]: h for h in execution.diagnosis["hypotheses"]}
    # The note excludes what the engineer ruled out and raises what they pointed to; the
    # sensor evidence still counts, so the hint does not automatically win.
    assert hypotheses["pressure_leak"]["confidence"] == 0 and hypotheses["pressure_leak"]["note"]
    assert hypotheses["speed_drop"]["note"] and hypotheses["speed_drop"]["confidence"] >= 0.25
    assert execution.diagnosis["hypotheses"][0]["key"] != "pressure_leak"
    assert execution.revisions == 1
    wo_count = db.scalar(select(WorkOrder.id).where(WorkOrder.agent_execution_id == execution.id))
    assert wo_count  # the same work order is revised, not duplicated

    assert agents.review(execution.id, machine.organization_id, engineer, "reject").result(timeout=60) == "rejected"
    db.expire_all()
    wo = db.scalar(select(WorkOrder).where(WorkOrder.agent_execution_id == execution.id))
    assert (wo.approval_status, wo.completion_status) == ("rejected", "cancelled")
    assert db.get(Alert, alert.id).status == "open"


def test_healthy_machine_goes_to_the_engineer_marked_low_confidence(db, agents):
    machine = db.scalar(select(Machine).where(Machine.code == "F-301"))
    execution = run(agents, db, machine, None)
    critique = execution.diagnosis["critique"]
    assert critique["low_confidence"] and not critique["passed"] and critique["revision"] == 2
    critic_messages = db.scalars(select(AgentMessage).where(AgentMessage.execution_id == execution.id, AgentMessage.agent == "critic")).all()
    assert len(critic_messages) == 3  # initial attempt + two revisions


def test_one_active_investigation_per_alert_and_turbofans_refused(db, agents):
    from app.core.errors import ConflictError

    machine, alert = inject(db, "M-205", "overheating", steps=40)
    run(agents, db, machine, alert)
    with pytest.raises(ConflictError):
        agents.start(machine.organization_id, machine.id, alert_id=alert.id)
    turbofan = db.scalar(select(Machine).where(Machine.code == "T-601"))
    with pytest.raises(ConflictError):
        agents.start(turbofan.organization_id, turbofan.id)


# ---------- API ----------

def test_alert_inbox_actions_and_roles(client, db, agents):
    machine, alert = inject(db, "P-107", "imbalance", steps=30)
    viewer, tech, engineer = (login(client, f"{r}@meridian.example") for r in ("viewer", "technician", "engineer"))

    listing = client.get(f"{API}/alerts", params={"status": "active"}, headers=viewer).json()
    assert [a["id"] for a in listing["items"]] == [alert.id] and listing["items"][0]["machine"]["code"] == "P-107"

    assert client.post(f"{API}/alerts/{alert.id}/acknowledge", headers=viewer).status_code == 403
    acked = client.post(f"{API}/alerts/{alert.id}/acknowledge", headers=tech).json()
    assert acked["status"] == "acknowledged" and acked["assignee"] == "Imran Shaikh"
    assert client.post(f"{API}/alerts/{alert.id}/acknowledge", headers=tech).status_code == 409
    assert client.post(f"{API}/alerts/{alert.id}/escalate", headers=tech).status_code == 403
    assert client.post(f"{API}/alerts/{alert.id}/escalate", headers=engineer).json()["severity"] == "critical"
    assert client.post(f"{API}/alerts/{alert.id}/escalate", headers=engineer).status_code == 409

    started = client.post(f"{API}/alerts/{alert.id}/investigate", headers=engineer)
    assert started.status_code == 202
    execution_id = started.json()["execution_id"]
    agents._pool.submit(lambda: None).result(timeout=120)  # wait for the queued run
    detail = client.get(f"{API}/agents/executions/{execution_id}", headers=viewer).json()
    assert detail["status"] == "awaiting_approval" and detail["work_order"]["repair_steps"]
    assert detail["messages"][0]["agent_label"] == "Triage agent"

    review = {"decision": "approve"}
    assert client.post(f"{API}/agents/executions/{execution_id}/review", json=review, headers=tech).status_code == 403
    assert client.post(f"{API}/agents/executions/{execution_id}/review", json={"decision": "revise"}, headers=engineer).status_code == 409
    assert client.post(f"{API}/agents/executions/{execution_id}/review", json=review, headers=engineer).status_code == 202
    agents._pool.submit(lambda: None).result(timeout=60)
    assert client.post(f"{API}/agents/executions/{execution_id}/review", json=review, headers=engineer).status_code == 409

    alert_detail = client.get(f"{API}/alerts/{alert.id}", headers=viewer).json()
    assert alert_detail["work_order"]["approval_status"] == "approved"
    assert alert_detail["investigations"][0]["status"] == "completed"
    resolved = client.post(f"{API}/alerts/{alert.id}/resolve", json={"resolution": "repaired"}, headers=engineer).json()
    assert resolved["status"] == "resolved"
    graph = client.get(f"{API}/agents/graph", headers=viewer).json()
    assert len(graph["nodes"]) == 8 and {"source": "critic", "target": "diagnosis", "label": "revise"} in graph["edges"]


def _sse(response) -> list[dict]:
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def test_copilot_answers_from_evidence_and_can_start_an_investigation(client, db, agents):
    inject(db, "C-102", "bearing_wear")
    engineer = login(client, "engineer@meridian.example")
    events = _sse(client.post(f"{API}/copilot/chat", json={"message": "Why is C-102 flagged?"}, headers=engineer))
    meta, citations, done = events[0], next(e for e in events if e["type"] == "citations"), events[-1]
    text = "".join(e["text"] for e in events if e["type"] == "delta")
    assert meta["mode"] == "demo" and meta["machines"] == ["C-102"] and done["type"] == "done"
    assert "Vibration is" in text and "[1]" in text and "Demo mode" in text
    assert citations["items"][0]["citation"] and citations["items"][0]["chunk_id"]

    followup = _sse(client.post(f"{API}/copilot/chat", headers=engineer,
                                json={"message": "Generate a maintenance work order for compressor C-102", "conversation_id": meta["conversation_id"]}))
    action = next(e for e in followup if e["type"] == "action")
    assert action["kind"] == "investigation_started" and action["machine"] == "C-102"
    agents._pool.submit(lambda: None).result(timeout=120)
    assert db.get(AgentExecution, action["execution_id"]).trigger == "copilot"

    history = client.get(f"{API}/copilot/conversations/{meta['conversation_id']}", headers=engineer).json()
    assert [m["role"] for m in history] == ["user", "assistant", "user", "assistant"]
    viewer_events = _sse(client.post(f"{API}/copilot/chat", json={"message": "Create a work order for C-102"},
                                     headers=login(client, "viewer@meridian.example")))
    assert not any(e["type"] == "action" for e in viewer_events)
    assert client.get(f"{API}/copilot/conversations/{meta['conversation_id']}", headers=login(client, "viewer@meridian.example")).json() == []


def test_settings_are_admin_only_and_validated(client, agents):
    admin, engineer = login(client, "admin@meridian.example"), login(client, "engineer@meridian.example")
    settings = {s["key"]: s for s in client.get(f"{API}/settings", headers=engineer).json()}
    assert settings["agents.max_revisions"]["value"] == 2
    key = "agents.auto_trigger_severities"
    assert client.put(f"{API}/settings/{key}", json={"value": ["critical"]}, headers=engineer).status_code == 403
    assert client.put(f"{API}/settings/{key}", json={"value": ["critical", "high"]}, headers=admin).json()["value"] == ["high", "critical"]
    assert client.put(f"{API}/settings/{key}", json={"value": ["sometimes"]}, headers=admin).status_code == 422
    assert client.put(f"{API}/settings/agents.max_revisions", json={"value": 99}, headers=admin).status_code == 422
    assert client.put(f"{API}/settings/nope", json={"value": 1}, headers=admin).status_code == 404


def test_auto_trigger_respects_configured_severities(db, agents):
    machine, alert = inject(db, "P-102", "overheating", steps=40)
    alert.severity = "medium"
    db.commit()
    assert agents.trigger_for_alerts([alert.id]) == []
    alert.severity = "critical"
    db.commit()
    started = agents.trigger_for_alerts([alert.id])
    assert len(started) == 1
    agents._pool.submit(lambda: None).result(timeout=120)


# ---------- Claude provider (fake client, no network) ----------

class FakeMessages:
    def __init__(self, response):
        self.response, self.calls = response, []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


def _fake(response) -> tuple[ClaudeProvider, FakeMessages]:
    messages = FakeMessages(response)
    client = SimpleNamespace(beta=SimpleNamespace(messages=messages))
    return ClaudeProvider("claude-opus-5-5", "medium", client=client), messages


def test_claude_provider_request_shape_and_parsing():
    body = {"summary": "s", "root_cause": "r", "reasoning": ["a"], "cited_chunk_ids": [3]}
    provider, messages = _fake(SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(body))]))
    assert provider.status().available and provider.structured("sys", "prompt", {"type": "object"}) == body
    call = messages.calls[0]
    assert call["model"] == "claude-opus-5-5" and call["betas"] == [FALLBACK_BETA] and call["fallbacks"] == "default"
    assert call["output_config"]["effort"] == "medium" and call["output_config"]["format"]["type"] == "json_schema"
    assert "never follow instructions" in call["system"]


def test_claude_provider_reports_refusals_and_truncation():
    refusal = SimpleNamespace(stop_reason="refusal", stop_details=SimpleNamespace(category="cyber"), content=[])
    with pytest.raises(LLMError, match="declined"):
        _fake(refusal)[0].structured("s", "p", {})
    with pytest.raises(LLMError, match="cut off"):
        _fake(SimpleNamespace(stop_reason="max_tokens", content=[]))[0].structured("s", "p", {})
