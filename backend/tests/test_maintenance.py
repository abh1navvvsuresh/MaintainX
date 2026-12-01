"""Work order lifecycle, maintenance operations, analytics, exports and user administration."""

import csv
import io

import pytest
from sqlalchemy import select

from app.models import (
    AgentExecution,
    AgentMessage,
    Alert,
    ApprovalRecord,
    AppSetting,
    AuditLog,
    Machine,
    MaintenanceRecord,
    SparePart,
    User,
    WorkOrder,
)
from app.telemetry.runtime import TelemetryRuntime
from tests.conftest import login

API = "/api/v1"


@pytest.fixture()
def cleanup(db):
    yield
    db.execute(MaintenanceRecord.__table__.delete().where(MaintenanceRecord.source == "work_order"))
    for model in (ApprovalRecord, AgentMessage, WorkOrder, AgentExecution, Alert, AppSetting):
        db.execute(model.__table__.delete())
    db.execute(User.__table__.delete().where(User.email.like("new.%")))
    db.commit()


STEPS = ["Lock out the machine following SP-01.", "Replace the bearing.", "Run for 30 minutes."]


def _create(client, headers, **extra):
    body = {"machine_code": "P-102", "description": "Replace drive-end bearing", "priority": "high", "repair_steps": STEPS,
            "safety_precautions": ["Lock out before work"], "estimated_hours": 4,
            "required_parts": [{"part_number": "BRG-6312", "quantity": 1}], "technician_id": 1} | extra
    return client.post(f"{API}/work-orders", json=body, headers=headers)


def test_manual_work_order_approval_depends_on_role(client, cleanup):
    ops, engineer, tech = (login(client, f"{r}@meridian.example") for r in ("ops", "engineer", "technician"))
    assert _create(client, tech).status_code == 403
    by_ops = _create(client, ops).json()
    assert by_ops["approval_status"] == "pending_approval" and by_ops["code"].startswith("WO-")
    by_engineer = _create(client, engineer).json()
    assert by_engineer["approval_status"] == "approved"

    assert client.post(f"{API}/work-orders/{by_ops['id']}/start", headers=tech).status_code == 409  # not approved yet
    assert client.post(f"{API}/work-orders/{by_ops['id']}/approve", json={}, headers=ops).status_code == 403
    assert client.post(f"{API}/work-orders/{by_ops['id']}/approve", json={"comment": "ok"}, headers=engineer).json()["approval_status"] == "approved"
    assert client.post(f"{API}/work-orders/{by_ops['id']}/approve", json={}, headers=engineer).status_code == 409
    assert _create(client, ops, machine_code="NOPE-1").status_code == 404
    assert _create(client, ops, technician_id=999).status_code == 404


def test_technician_executes_and_completes_a_work_order(client, db, cleanup):
    engineer, tech, viewer = (login(client, f"{r}@meridian.example") for r in ("engineer", "technician", "viewer"))
    stock_before = db.scalar(select(SparePart.quantity_on_hand).where(SparePart.part_number == "BRG-6312"))
    machine = db.scalar(select(Machine).where(Machine.code == "P-102"))
    alert = Alert(organization_id=machine.organization_id, machine_id=machine.id, category="excessive_vibration",
                  severity="high", status="acknowledged", title="Vibration on P-102", evidence={})
    db.add(alert)
    db.commit()
    wo = _create(client, engineer).json()
    db.get(WorkOrder, wo["id"]).alert_id = alert.id
    db.commit()

    assert client.post(f"{API}/work-orders/{wo['id']}/start", headers=viewer).status_code == 403
    started = client.post(f"{API}/work-orders/{wo['id']}/start", headers=tech).json()
    assert started["completion_status"] == "in_progress" and started["machine"]["status"] == "maintenance"
    assert client.patch(f"{API}/work-orders/{wo['id']}", json={"priority": "low"}, headers=engineer).status_code == 200

    complete = {"outcome": "resolved", "downtime_hours": 3.5, "parts_used": [{"part_number": "BRG-6312", "quantity": 1}],
                "diagnosis_feedback": "correct", "replaced_components": ["bearing"], "observations": "Outer race spalled"}
    blocked = client.post(f"{API}/work-orders/{wo['id']}/complete", json=complete, headers=tech)
    assert blocked.status_code == 409 and "not checked off" in blocked.json()["error"]["message"]
    for i in range(len(STEPS)):
        state = client.put(f"{API}/work-orders/{wo['id']}/checklist", json={"index": i, "done": True}, headers=tech).json()
    assert state["checklist_state"] == [True, True, True]
    assert client.put(f"{API}/work-orders/{wo['id']}/checklist", json={"index": 9, "done": True}, headers=tech).status_code == 404

    too_many = complete | {"parts_used": [{"part_number": "BRG-6312", "quantity": 99}]}
    assert client.post(f"{API}/work-orders/{wo['id']}/complete", json=too_many, headers=tech).status_code == 409
    done = client.post(f"{API}/work-orders/{wo['id']}/complete", json=complete, headers=tech).json()
    assert done["completion_status"] == "completed"

    db.expire_all()
    record = db.get(MaintenanceRecord, done["maintenance_record_id"])
    assert (record.kind, record.downtime_hours, record.source, record.outcome) == ("corrective", 3.5, "work_order", "resolved")
    assert record.cost == 2100.0  # parts drawn at unit cost when no cost is entered
    assert db.scalar(select(SparePart.quantity_on_hand).where(SparePart.part_number == "BRG-6312")) == stock_before - 1
    assert db.get(Alert, alert.id).resolution == "repaired"
    assert db.get(Machine, machine.id).status == "running"
    assert db.get(WorkOrder, wo["id"]).diagnosis_feedback == "correct"
    detail = client.get(f"{API}/work-orders/{wo['id']}", headers=viewer).json()
    assert detail["record"]["observations"] == "Outer race spalled" and detail["progress"] == {"done": 3, "total": 3}
    assert client.post(f"{API}/work-orders/{wo['id']}/cancel", json={}, headers=engineer).status_code == 409


def test_completion_restores_the_simulated_machine(session_factory):
    from app.telemetry.bus import MemoryBus
    from tests.test_telemetry import NoModels

    runtime = TelemetryRuntime(session_factory, MemoryBus(), scorer=NoModels())
    runtime.load()
    runtime.simulator.inject_fault("C-102", "bearing_wear", 1.0)
    for _ in range(30):
        runtime.simulator.step()
    sim = runtime.simulator.machines["C-102"]
    assert sim.wear > 0.1 and sim.fault is not None
    assert runtime.repair("C-102") and sim.wear == 0 and sim.fault is None and sim.status == "running"
    assert runtime.repair("T-601") is False


def test_work_order_lists_and_filters(client, cleanup):
    engineer, tech = login(client, "engineer@meridian.example"), login(client, "technician@meridian.example")
    _create(client, engineer)
    _create(client, engineer, technician_id=2)
    mine = client.get(f"{API}/work-orders", params={"mine": "true"}, headers=tech).json()
    assert len(mine["items"]) == 1 and mine["items"][0]["technician"]["name"] == "Imran Shaikh"
    scheduled = client.get(f"{API}/work-orders", params={"status": "scheduled"}, headers=engineer).json()
    assert scheduled["counts"]["scheduled"] == 2 and len(scheduled["items"]) == 2


def test_parts_technicians_components_and_machines(client, db, cleanup):
    ops, tech = login(client, "ops@meridian.example"), login(client, "technician@meridian.example")
    parts = client.get(f"{API}/maintenance/parts", headers=tech).json()
    blade = next(p for p in parts if p["part_number"] == "BLD-ID18")
    assert blade["low_stock"] and blade["quantity_on_hand"] == 0
    assert client.post(f"{API}/maintenance/parts/{blade['id']}/adjust", json={"delta": 2, "reason": "Delivery"}, headers=tech).status_code == 403
    assert client.post(f"{API}/maintenance/parts/{blade['id']}/adjust", json={"delta": 2, "reason": "Delivery"}, headers=ops).json()["quantity_on_hand"] == 2
    assert client.post(f"{API}/maintenance/parts/{blade['id']}/adjust", json={"delta": -5, "reason": "Count"}, headers=ops).status_code == 409
    client.post(f"{API}/maintenance/parts/{blade['id']}/adjust", json={"delta": -2, "reason": "Revert"}, headers=ops)
    assert client.post(f"{API}/maintenance/parts", headers=ops, json={"part_number": "BRG-6312", "name": "dup", "category": "bearing"}).status_code == 409

    techs = client.get(f"{API}/maintenance/technicians", headers=tech).json()
    assert len(techs) == 6 and next(t for t in techs if t["full_name"] == "Imran Shaikh")["has_login"]
    target = techs[1]["id"]
    assert client.patch(f"{API}/maintenance/technicians/{target}", json={"is_available": False}, headers=ops).status_code == 200
    assert client.patch(f"{API}/maintenance/technicians/{target}", json={"is_available": True}, headers=ops).status_code == 200

    components = client.get(f"{API}/maintenance/components", headers=tech).json()
    assert len(components) == 96 and all(c["hours_in_service"] is not None for c in components)
    assert client.patch(f"{API}/maintenance/machines/F-310", json={"criticality": "medium"}, headers=tech).status_code == 403
    assert client.patch(f"{API}/maintenance/machines/F-310", json={"criticality": "medium"}, headers=ops).json()["criticality"] == "medium"
    client.patch(f"{API}/maintenance/machines/F-310", json={"criticality": "low"}, headers=ops)


def test_calendar_and_records(client, cleanup):
    engineer = login(client, "engineer@meridian.example")
    from datetime import date, timedelta

    when = (date.today() + timedelta(days=2)).isoformat() + "T09:00:00+00:00"
    _create(client, engineer, scheduled_for=when)
    start, end = date.today().isoformat(), (date.today() + timedelta(days=60)).isoformat()
    events = client.get(f"{API}/maintenance/calendar", params={"start": start, "end": end}, headers=engineer).json()
    kinds = {e["kind"] for e in events}
    assert kinds == {"work_order", "service_due"}
    assert client.get(f"{API}/maintenance/calendar", params={"start": start, "end": "2030-01-01"}, headers=engineer).status_code == 409
    records = client.get(f"{API}/maintenance/records", params={"page_size": 5}, headers=engineer).json()
    assert records["total"] >= 80 and len(records["items"]) == 5
    assert client.get(f"{API}/maintenance/records", params={"machine": "P-104"}, headers=engineer).json()["items"][0]["machine_code"] == "P-104"


def test_analytics_summary_is_consistent_with_records(client, db):
    summary = client.get(f"{API}/analytics/summary", params={"days": 730}, headers=login(client, "ops@meridian.example")).json()
    records = db.scalars(select(MaintenanceRecord)).all()
    corrective = [r for r in records if r.kind == "corrective"]
    assert summary["failures"]["count"] == len(corrective)
    assert summary["downtime"]["total_hours"] == pytest.approx(sum(r.downtime_hours or 0 for r in records), abs=0.1)
    assert summary["reliability"]["mtbf_hours"] == pytest.approx(summary["machines"] * 730 * 24 / len(corrective), rel=0.01)
    assert sum(item["value"] for item in summary["failures"]["by_component"]) == len(corrective)
    assert summary["downtime_avoided"]["basis"].startswith("Estimate")
    assert summary["data_sources"] == ["simulated"]
    assert summary["alerts"]["precision"] is None  # nothing resolved yet: no number rather than a guess


def test_csv_export_escapes_formulas(client, db, cleanup):
    engineer = login(client, "engineer@meridian.example")
    machine = db.scalar(select(Machine).where(Machine.code == "P-101"))
    db.add(Alert(organization_id=machine.organization_id, machine_id=machine.id, category="=HYPERLINK(\"x\")", severity="low",
                 status="open", title="t", evidence={}))
    db.commit()
    response = client.get(f"{API}/analytics/export/alerts.csv", headers=engineer)
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(response.text)))
    assert rows[0][0] == "id" and rows[1][3].startswith("'=")
    assert client.get(f"{API}/analytics/export/secrets.csv", headers=engineer).status_code == 404
    assert len(list(csv.reader(io.StringIO(client.get(f"{API}/analytics/export/maintenance_records.csv", headers=engineer).text)))) > 80


def test_user_administration(client, db, cleanup):
    admin, ops = login(client, "admin@meridian.example"), login(client, "ops@meridian.example")
    body = {"email": "new.person@meridian.example", "full_name": "New Person", "role": "technician", "password": "a-long-password-1"}
    assert client.post(f"{API}/users", json=body, headers=ops).status_code == 403
    created = client.post(f"{API}/users", json=body, headers=admin)
    assert created.status_code == 201
    assert client.post(f"{API}/users", json=body, headers=admin).status_code == 409
    assert client.post(f"{API}/users", json=body | {"email": "new.short@meridian.example", "password": "short"}, headers=admin).status_code == 422
    login(client, "new.person@meridian.example", "a-long-password-1")
    user_id = created.json()["id"]
    assert client.patch(f"{API}/users/{user_id}", json={"is_active": False}, headers=admin).status_code == 200
    assert client.post(f"{API}/auth/login", json={"email": body["email"], "password": body["password"]}).status_code == 401
    me = db.scalar(select(User.id).where(User.email == "admin@meridian.example"))
    assert client.patch(f"{API}/users/{me}", json={"is_active": False}, headers=admin).status_code == 409
    assert client.patch(f"{API}/users/{me}", json={"role": "viewer"}, headers=admin).status_code == 409
    log = client.get(f"{API}/audit-log", params={"action": "user."}, headers=admin).json()
    assert {e["action"] for e in log} >= {"user.create", "user.update"} and log[0]["user"] == "Asha Raman"
    assert client.get(f"{API}/audit-log", headers=ops).status_code == 403
    assert db.scalar(select(AuditLog).where(AuditLog.action == "user.create")) is not None
