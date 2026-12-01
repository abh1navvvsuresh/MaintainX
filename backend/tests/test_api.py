from sqlalchemy import func, select

from app.models import AuditLog, Machine, MaintenanceRecord, SensorReading
from tests.conftest import login

API = "/api/v1"


# ---------- auth ----------

def test_health(client):
    body = client.get(f"{API}/health").json()
    assert body["status"] == "ok"


def test_login_sets_cookie_and_returns_user(client):
    response = client.post(
        f"{API}/auth/login", json={"email": "engineer@meridian.example", "password": "test-only-password"}
    )
    assert response.status_code == 200
    assert response.json()["user"]["role"] == "maintenance_engineer"
    assert "mx_session" in response.cookies
    # The cookie alone authenticates follow-up requests.
    assert client.get(f"{API}/auth/me").json()["email"] == "engineer@meridian.example"


def test_login_rejects_wrong_password_and_audits_it(client, db):
    response = client.post(
        f"{API}/auth/login", json={"email": "admin@meridian.example", "password": "wrong"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "not_authenticated"
    assert db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == "auth.login_failed")) >= 1


def test_login_is_rate_limited(client):
    payload = {"email": "viewer@meridian.example", "password": "wrong"}
    statuses = [client.post(f"{API}/auth/login", json=payload).status_code for _ in range(11)]
    assert statuses[:10] == [401] * 10
    assert statuses[10] == 429


def test_protected_routes_require_authentication(client):
    for path in ("/machines", "/dashboard/summary", "/auth/me", "/users"):
        assert client.get(f"{API}{path}").status_code == 401, path


def test_tampered_token_is_rejected(client):
    headers = login(client, "admin@meridian.example")
    headers["Authorization"] += "x"
    assert client.get(f"{API}/auth/me", headers=headers).status_code == 401


# ---------- RBAC ----------

def test_only_admin_can_list_users(client):
    assert client.get(f"{API}/users", headers=login(client, "viewer@meridian.example")).status_code == 403
    response = client.get(f"{API}/users", headers=login(client, "admin@meridian.example"))
    assert response.status_code == 200
    assert len(response.json()) == 5
    assert all("password" not in key for user in response.json() for key in user)


def test_machine_creation_is_role_restricted_and_validated(client):
    facility_id = client.get(f"{API}/facilities", headers=login(client, "ops@meridian.example")).json()[0]["id"]
    payload = {
        "code": "p-199", "name": "Spare Transfer Pump", "equipment_type": "pump",
        "manufacturer": "Halvorsen Flow", "model": "HF-CW250", "location": "Stores",
        "facility_id": facility_id,
    }
    assert client.post(f"{API}/machines", json=payload, headers=login(client, "technician@meridian.example")).status_code == 403

    ops = login(client, "ops@meridian.example")
    created = client.post(f"{API}/machines", json=payload, headers=ops)
    assert created.status_code == 201
    assert created.json()["code"] == "P-199"
    assert created.json()["prediction"] is None

    assert client.post(f"{API}/machines", json=payload, headers=ops).status_code == 409
    bad = client.post(f"{API}/machines", json={**payload, "code": "P 200!", "equipment_type": "pump"}, headers=ops)
    assert bad.status_code == 422
    unknown = client.post(f"{API}/machines", json={**payload, "code": "X-1", "equipment_type": "toaster"}, headers=ops)
    assert unknown.status_code == 409


# ---------- machines ----------

def test_machine_list_pagination_and_sorting(client):
    headers = login(client, "viewer@meridian.example")
    first = client.get(f"{API}/machines", params={"page_size": 8, "sort": "code"}, headers=headers).json()
    assert first["total"] >= 20
    assert len(first["items"]) == 8
    codes = [m["code"] for m in first["items"]]
    assert codes == sorted(codes)

    second = client.get(f"{API}/machines", params={"page_size": 8, "page": 2}, headers=headers).json()
    assert not set(codes) & {m["code"] for m in second["items"]}

    descending = client.get(f"{API}/machines", params={"sort": "code", "order": "desc", "page_size": 5}, headers=headers).json()
    desc_codes = [m["code"] for m in descending["items"]]
    assert desc_codes == sorted(desc_codes, reverse=True)


def test_machine_list_filters_and_search(client):
    headers = login(client, "viewer@meridian.example")
    pumps = client.get(f"{API}/machines", params={"equipment_type": "pump", "page_size": 100}, headers=headers).json()
    assert pumps["total"] >= 4
    assert {m["equipment_type"] for m in pumps["items"]} == {"pump"}

    offline = client.get(f"{API}/machines", params={"status": "offline"}, headers=headers).json()
    assert [m["code"] for m in offline["items"]] == ["M-210"]

    search = client.get(f"{API}/machines", params={"search": "boiler"}, headers=headers).json()
    assert {m["code"] for m in search["items"]} == {"P-104", "F-301", "F-302"}


def test_machine_views_carry_latest_reading_but_no_fake_predictions(client):
    headers = login(client, "viewer@meridian.example")
    machine = client.get(f"{API}/machines/P-104", headers=headers).json()
    assert machine["latest_reading"]["source"] == "simulated"
    assert machine["latest_reading"]["temperature_c"] > 0
    assert machine["prediction"] is None  # no trained model has scored anything yet
    assert len(machine["components"]) == 4
    assert machine["maintenance_history"]
    assert machine["last_maintenance_at"] == machine["maintenance_history"][0]["performed_at"]


def test_machine_lookup_is_case_insensitive_and_404s(client):
    headers = login(client, "viewer@meridian.example")
    assert client.get(f"{API}/machines/p-104", headers=headers).status_code == 200
    missing = client.get(f"{API}/machines/NOPE-1", headers=headers)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


def test_telemetry_series_is_ordered_and_windowed(client):
    headers = login(client, "viewer@meridian.example")
    day = client.get(f"{API}/machines/C-102/telemetry", params={"hours": 24}, headers=headers).json()
    two_days = client.get(f"{API}/machines/C-102/telemetry", params={"hours": 48}, headers=headers).json()
    assert day["source_labels"] == ["simulated"]
    assert 140 <= len(day["points"]) <= 145  # 10-minute cadence
    assert len(two_days["points"]) > len(day["points"])
    stamps = [p["ts"] for p in day["points"]]
    assert stamps == sorted(stamps)
    assert client.get(f"{API}/machines/C-102/telemetry", params={"hours": 1000}, headers=headers).status_code == 422


def test_stopped_machines_report_no_motion(client):
    headers = login(client, "viewer@meridian.example")
    reading = client.get(f"{API}/machines/M-210", headers=headers).json()["latest_reading"]
    assert reading["speed_rpm"] == 0 and reading["vibration_mm_s"] == 0


# ---------- dashboard ----------

def test_dashboard_summary_matches_database(client, db):
    summary = client.get(f"{API}/dashboard/summary", headers=login(client, "ops@meridian.example")).json()
    total = db.scalar(select(func.count()).select_from(Machine))
    assert summary["total_machines"] == total
    assert sum(item["count"] for item in summary["by_status"]) == total
    assert sum(item["count"] for item in summary["by_equipment_type"]) == total
    assert sum(item["count"] for item in summary["by_facility"]) == total
    assert summary["active_alerts"] == 0
    assert summary["pending_work_orders"] == 0
    assert summary["telemetry"]["sources"] == ["simulated"]
    assert summary["telemetry"]["readings_last_24h"] > 0


def test_dashboard_never_reports_model_outputs_without_models(client):
    predictions = client.get(f"{API}/dashboard/summary", headers=login(client, "ops@meridian.example")).json()["predictions"]
    assert predictions == {
        "models_available": False,
        "average_health_score": None,
        "machines_scored": 0,
        "predicted_failures_24h": None,
    }


def test_dashboard_maintenance_window_changes_totals(client, db):
    headers = login(client, "ops@meridian.example")
    week = client.get(f"{API}/dashboard/summary", params={"days": 7}, headers=headers).json()["maintenance"]
    year = client.get(f"{API}/dashboard/summary", params={"days": 365}, headers=headers).json()["maintenance"]
    assert week["window_days"] == 7 and year["window_days"] == 365
    assert year["records"] > week["records"]
    assert year["records"] <= db.scalar(select(func.count()).select_from(MaintenanceRecord))
    assert sum(item["count"] for item in year["by_kind"]) == year["records"]
    assert year["data_sources"] == ["simulated"]


def test_telemetry_activity_buckets_sum_to_reading_count(client, db):
    activity = client.get(f"{API}/dashboard/telemetry-activity", params={"hours": 168}, headers=login(client, "viewer@meridian.example")).json()
    assert activity["sources"] == ["simulated"]
    assert len(activity["buckets"]) >= 48
    total = db.scalar(
        select(func.count()).select_from(SensorReading).join(Machine, Machine.id == SensorReading.machine_id)
    )
    assert sum(b["readings"] for b in activity["buckets"]) == total
    buckets = [b["bucket"] for b in activity["buckets"]]
    assert buckets == sorted(buckets)


# ---------- production hardening ----------

def test_security_headers_and_no_store(client):
    response = client.get(f"{API}/health")
    assert response.headers["x-content-type-options"] == "nosniff" and response.headers["x-frame-options"] == "DENY"
    assert response.headers["cache-control"] == "no-store"


def test_api_rate_limit_returns_429(client):
    from app.main import app

    limiter = app.state.api_limiter
    original = limiter.max_attempts
    limiter.max_attempts = 3
    try:
        statuses = [client.get(f"{API}/auth/me").status_code for _ in range(4)]
        assert statuses[:3] == [401, 401, 401] and statuses[3] == 429
        assert client.get(f"{API}/health").status_code == 200  # health checks are never limited
    finally:
        limiter.max_attempts = original
        limiter.reset()


def test_metrics_endpoint_exposes_counters(client):
    client.get(f"{API}/health")
    text = client.get("/metrics").text
    assert 'maintainx_http_requests_total{method="GET",status="2xx"}' in text
    assert "maintainx_alerts_active 0" in text and "maintainx_http_request_duration_seconds_bucket" in text


def test_integrations_and_drift_reports(client):
    ops = login(client, "ops@meridian.example")
    assert client.get(f"{API}/system/integrations", headers=login(client, "viewer@meridian.example")).status_code == 403
    keys = {i["key"]: i for i in client.get(f"{API}/system/integrations", headers=ops).json()}
    assert keys["llm"]["status"] == "demo" and keys["redis"]["status"] == "not_configured" and keys["langfuse"]["status"] == "not_integrated"
    report = client.get(f"{API}/system/drift", params={"hours": 12}, headers=ops).json()
    assert len(report["sensors"]) == 4
    for sensor in report["sensors"]:  # seed data is stationary: no drift, or too little data to say
        assert sensor["status"] in ("stable", "insufficient_data"), sensor
