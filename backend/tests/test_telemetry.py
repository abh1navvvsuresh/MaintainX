"""Simulator, detection rules, stream backends, the ingest runtime and its control API."""

import asyncio
from statistics import fmean

import pytest
from sqlalchemy import func, select

from app.api.telemetry import get_runtime
from app.main import app
from app.models import Alert, Anomaly, AuditLog, Machine, SensorReading
from app.telemetry.bus import MemoryBus, RedisStreamBus
from app.telemetry.features import FEATURE_NAMES, RULE_CONSECUTIVE, RollingFeatures, ThresholdRules, residuals
from app.telemetry.profiles import PROFILES, SENSOR_KEYS, EquipmentType, expected_value
from app.telemetry.runtime import ORIGIN, TelemetryRuntime
from app.telemetry.scoring import OnlineScorer
from app.telemetry.simulator import FAULTS, MachineSim, Simulator
from tests.conftest import login

API = "/api/v1"


def run(coro):
    return asyncio.run(coro)


def _sim(status: str = "running", equipment: str = "pump", seed: int = 3) -> tuple[Simulator, MachineSim]:
    machine = MachineSim("P-1", equipment, status)
    return Simulator([machine], seed=seed), machine


def _mean(sim: Simulator, sensor: str, steps: int = 40) -> float:
    return fmean(getattr(sim.step()[0], sensor) for _ in range(steps))


class NoModels(OnlineScorer):
    """Scorer stand-in so runtime tests exercise the rules-only path deterministically."""

    def __init__(self) -> None:
        self.available, self.reason, self.meta = False, "disabled in tests", {}


# ---------- simulator ----------

def test_simulator_is_deterministic_for_a_seed():
    a, b = _sim(seed=11)[0], _sim(seed=11)[0]
    assert [a.step()[0] for _ in range(20)] == [b.step()[0] for _ in range(20)]
    assert _sim(seed=12)[0].step()[0] != _sim(seed=11)[0].step()[0]


def test_healthy_readings_stay_near_the_expected_value_for_their_load():
    sim, machine = _sim()
    for _ in range(200):
        reading = sim.step()[0].as_dict()
        z = residuals(machine.equipment_type, reading)
        assert all(abs(value) < 5 for value in z.values()), z


def test_stopped_machines_emit_ambient_readings_and_do_not_wear():
    sim, machine = _sim(status="maintenance")
    reading = sim.step()[0]
    assert reading.stopped and reading.speed_rpm == 0 and reading.vibration_mm_s == 0
    assert machine.wear == 0 and machine.true_rul_hours is None
    with pytest.raises(ValueError):
        sim.inject_fault("P-1", "imbalance", 0.5)


@pytest.mark.parametrize(
    ("fault", "sensor", "direction"),
    [("imbalance", "vibration_mm_s", 1), ("overheating", "temperature_c", 1), ("pressure_leak", "pressure_bar", -1), ("speed_drop", "speed_rpm", -1)],
)
def test_each_fault_moves_its_sensor_in_the_right_direction(fault, sensor, direction):
    sim, _ = _sim()
    before = _mean(sim, sensor)
    sim.inject_fault("P-1", fault, 1.0)
    for _ in range(FAULTS[fault].ramp_steps):
        sim.step()
    after = _mean(sim, sensor)
    assert (after - before) * direction > 0.15 * before
    sim.clear_fault("P-1")
    assert abs(_mean(sim, sensor) - before) < 0.05 * before  # clearing restores normal operation


def test_fault_effect_ramps_in_and_scales_with_severity():
    sim, machine = _sim()
    sim.inject_fault("P-1", "overheating", 0.5)
    sim.step()
    early = machine.fault.strength
    for _ in range(FAULTS["overheating"].ramp_steps):
        sim.step()
    assert 0 < early < machine.fault.strength == 0.5


def test_bearing_wear_degrades_until_the_machine_fails():
    sim, machine = _sim()
    healthy_vibration = _mean(sim, "vibration_mm_s")
    sim.inject_fault("P-1", "bearing_wear", 1.0)
    rul_at_start = machine.true_rul_hours
    assert 20 < rul_at_start < 40  # about 170 steps of ten simulated minutes
    steps, worn = 0, []
    while not machine.failed and steps < 400:
        reading = sim.step()[0]
        steps += 1
        if machine.wear > 0.8 and not machine.failed:
            worn.append(reading.vibration_mm_s)
    assert fmean(worn) > 1.8 * healthy_vibration  # averaged: single worn readings are noisy
    assert machine.failed and machine.status == "offline" and 150 < steps < 200
    assert machine.true_rul_hours == 0 and sim.step()[0].stopped

    sim.reset()
    assert not machine.failed and machine.wear == 0 and machine.fault is None and machine.status == "running"


# ---------- features and rules ----------

def test_residuals_are_load_compensated():
    profile = PROFILES[EquipmentType.PUMP]
    for load in (30.0, 72.0, 95.0):
        reading = {sensor: expected_value(profile, sensor, load) for sensor in SENSOR_KEYS} | {"load_pct": load}
        assert all(abs(v) < 1e-9 for v in residuals("pump", reading).values())
    hot = {sensor: expected_value(profile, sensor, 72.0) for sensor in SENSOR_KEYS} | {"load_pct": 72.0}
    hot["temperature_c"] += 3 * profile.temperature_c.noise
    assert residuals("pump", hot)["temperature_c"] == pytest.approx(3.0)


def test_rolling_features_cover_every_model_input():
    rolling = RollingFeatures()
    features = {}
    for i in range(50):
        features = rolling.update(dict.fromkeys(SENSOR_KEYS, float(i)), 70.0)
    assert list(features) == FEATURE_NAMES
    assert features["vibration_mm_s_now"] == 49
    assert features["vibration_mm_s_mean_short"] == pytest.approx(46.5)  # last 6: 44..49
    assert features["vibration_mm_s_mean_long"] == pytest.approx(31.5)  # last 36: 14..49
    assert features["vibration_mm_s_trend"] == pytest.approx(15.0)


def test_threshold_rule_needs_consecutive_breaches():
    rules = ThresholdRules()
    calm = dict.fromkeys(SENSOR_KEYS, 0.5)
    spike = calm | {"vibration_mm_s": 9.5}
    assert rules.update(spike) == [] and rules.update(calm) == []  # a single spike is ignored
    hits = [rules.update(spike) for _ in range(RULE_CONSECUTIVE)]
    assert hits[:-1] == [[]] * (RULE_CONSECUTIVE - 1)
    assert [(h.category, h.severity) for h in hits[-1]] == [("excessive_vibration", "high")]
    assert "above" in hits[-1][0].description
    low = rules.update(calm | {"pressure_bar": -20})  # different sensor starts its own streak
    assert low == []


# ---------- stream backends ----------

def test_memory_bus_delivers_in_order_and_times_out_when_empty():
    async def scenario():
        bus = MemoryBus()
        assert await bus.consume(timeout=0.05) == []
        for i in range(3):
            await bus.publish({"tick": i})
        return await bus.consume(timeout=0.05)

    assert [e["tick"] for e in run(scenario())] == [0, 1, 2]


def test_redis_stream_bus_round_trips_and_acknowledges():
    fakeredis = pytest.importorskip("fakeredis")

    async def scenario():
        client = fakeredis.FakeAsyncRedis(decode_responses=True)
        bus = RedisStreamBus(client)
        assert await bus.consume(timeout=0.05) == []
        for i in range(3):
            await bus.publish({"tick": i, "readings": [{"code": "P-101", "temperature_c": 61.5}]})
        events = await bus.consume(timeout=0.05)
        pending = await client.xpending("telemetry:readings", "ingest")
        again = await bus.consume(timeout=0.05)
        await bus.close()
        return events, pending["pending"], again

    events, pending, again = run(scenario())
    assert [e["tick"] for e in events] == [0, 1, 2]
    assert events[0]["readings"][0]["temperature_c"] == 61.5
    assert pending == 0 and again == []  # acknowledged, so nothing is redelivered


# ---------- ingest runtime ----------

@pytest.fixture()
def runtime(session_factory, db):
    rt = TelemetryRuntime(session_factory, MemoryBus(), scorer=NoModels())
    rt.load()
    yield rt
    rt.reset()
    db.execute(Alert.__table__.delete())
    db.execute(Anomaly.__table__.delete())
    db.commit()


def test_runtime_excludes_benchmark_turbofans(runtime):
    codes = set(runtime.simulator.machines)
    assert "P-104" in codes and not any(code.startswith("T-") for code in codes)
    assert runtime.status()["model_scoring"] is False


def test_runtime_persists_every_reading_as_simulated(runtime, db):
    before = db.scalar(select(func.count()).select_from(SensorReading))
    message = run(runtime.tick_once())
    assert message["type"] == "tick" and len(message["readings"]) == len(runtime.simulator.machines)
    assert db.scalar(select(func.count()).select_from(SensorReading)) - before == len(runtime.simulator.machines)
    newest = db.scalar(select(SensorReading).order_by(SensorReading.ts.desc()).limit(1))
    assert newest.source == "simulated"
    assert "machine_id" not in message["readings"][0]


def test_healthy_fleet_raises_no_alerts(runtime, db):
    async def scenario():
        for _ in range(60):
            await runtime.tick_once()

    run(scenario())
    assert db.scalar(select(func.count()).select_from(Alert)) == 0
    assert db.scalar(select(func.count()).select_from(Anomaly)) == 0


def test_injected_fault_raises_one_alert_and_anomalies(runtime, db):
    queue = runtime.subscribe()

    async def scenario():
        await runtime.tick_once()
        runtime.simulator.inject_fault("P-104", "imbalance", 1.0)
        messages = [await runtime.tick_once() for _ in range(20)]
        return [a for m in messages for a in m["alerts"]]

    alerts = run(scenario())
    assert [(a["machine_code"], a["category"]) for a in alerts] == [("P-104", "excessive_vibration")]  # deduplicated
    stored = db.scalars(select(Alert)).all()
    assert len(stored) == 1 and stored[0].status == "open" and alerts[0]["id"] == stored[0].id
    assert stored[0].evidence["origin"] == ORIGIN and stored[0].evidence["data_source"] == "simulated"
    assert stored[0].evidence["residual_sigma"]["vibration_mm_s"] > 5
    assert stored[0].evidence["prediction"] is None  # no model ran, so no model output is claimed
    anomalies = db.scalars(select(Anomaly)).all()
    assert 2 <= len(anomalies) <= 4  # cooldown: not one row per reading
    assert {a.sensor for a in anomalies} == {"vibration_mm_s"} and all(a.model_version_id is None for a in anomalies)
    assert queue.qsize() == 21 and queue.get_nowait()["type"] == "tick"


def test_run_to_failure_stops_the_machine_and_reset_recovers(runtime, db):
    async def scenario():
        runtime.simulator.inject_fault("C-102", "bearing_wear", 1.0)
        for _ in range(220):
            await runtime.tick_once()

    run(scenario())
    db.expire_all()
    assert db.scalar(select(Machine.status).where(Machine.code == "C-102")) == "offline"
    categories = set(db.scalars(select(Alert.category)))
    assert {"machine_failure", "excessive_vibration"} <= categories
    failure = db.scalar(select(Alert).where(Alert.category == "machine_failure"))
    assert failure.severity == "critical"

    runtime.reset()
    db.expire_all()
    assert db.scalar(select(Machine.status).where(Machine.code == "C-102")) == "running"
    assert set(db.scalars(select(Alert.status))) == {"resolved"}
    assert runtime.simulator.machines["C-102"].wear == 0 and runtime.simulator.step_count == 0


# ---------- control API ----------

@pytest.fixture()
def api_runtime(runtime):
    app.dependency_overrides[get_runtime] = lambda: runtime
    app.state.telemetry = runtime
    yield runtime
    del app.state.telemetry


def test_simulator_requires_auth_and_an_operational_role(client, api_runtime):
    assert client.get(f"{API}/telemetry/simulator").status_code == 401
    viewer = login(client, "viewer@meridian.example")
    assert client.get(f"{API}/telemetry/simulator", headers=viewer).status_code == 200  # watching is allowed
    assert client.post(f"{API}/telemetry/simulator/start", headers=viewer).status_code == 403
    technician = login(client, "technician@meridian.example")
    body = {"fault": "imbalance", "severity": 0.5}
    assert client.post(f"{API}/telemetry/simulator/machines/P-104/fault", json=body, headers=technician).status_code == 403


def test_simulator_control_flow(client, api_runtime, db):
    engineer = login(client, "engineer@meridian.example")
    status = client.get(f"{API}/telemetry/simulator", headers=engineer).json()
    assert status["running"] is False and status["bus_backend"] == "memory"
    assert {f["key"] for f in status["faults"]} == set(FAULTS)

    assert client.post(f"{API}/telemetry/simulator/start", headers=engineer).json()["running"] is True
    assert client.patch(f"{API}/telemetry/simulator", json={"tick_seconds": 0.5}, headers=engineer).json()["tick_seconds"] == 0.5
    assert client.patch(f"{API}/telemetry/simulator", json={"tick_seconds": 0.01}, headers=engineer).status_code == 422

    injected = client.post(f"{API}/telemetry/simulator/machines/p-104/fault", json={"fault": "overheating", "severity": 0.8}, headers=engineer).json()
    pump = next(m for m in injected["machines"] if m["code"] == "P-104")
    assert pump["fault"]["key"] == "overheating" and pump["fault"]["severity"] == 0.8

    assert client.post(f"{API}/telemetry/simulator/machines/P-104/fault", json={"fault": "gremlins"}, headers=engineer).status_code == 409
    assert client.post(f"{API}/telemetry/simulator/machines/T-601/fault", json={"fault": "imbalance"}, headers=engineer).status_code == 404
    assert client.post(f"{API}/telemetry/simulator/machines/M-210/fault", json={"fault": "imbalance"}, headers=engineer).status_code == 409  # offline

    tuned = client.patch(f"{API}/telemetry/simulator/machines/P-104", json={"load_setpoint": 95, "temperature_offset": 4}, headers=engineer).json()
    assert next(m for m in tuned["machines"] if m["code"] == "P-104")["load_setpoint"] == 95

    cleared = client.delete(f"{API}/telemetry/simulator/machines/P-104/fault", headers=engineer).json()
    assert next(m for m in cleared["machines"] if m["code"] == "P-104")["fault"] is None

    reset = client.post(f"{API}/telemetry/simulator/reset", headers=engineer).json()
    assert reset["running"] is False and reset["ticks"] == 0
    assert next(m for m in reset["machines"] if m["code"] == "P-104")["load_setpoint"] is None
    actions = set(db.scalars(select(AuditLog.action).where(AuditLog.action.like("simulator.%"))))
    assert {"simulator.start", "simulator.inject_fault", "simulator.reset"} <= actions


def test_websocket_needs_a_valid_ticket_and_streams_ticks(client, api_runtime):
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect) as rejected, client.websocket_connect(f"{API}/telemetry/ws?ticket=forged"):
        pass
    assert rejected.value.code == 4401

    headers = login(client, "viewer@meridian.example")
    ticket = client.get(f"{API}/telemetry/ws-ticket", headers=headers).json()["ticket"]
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {ticket}"}).status_code == 401  # not a session token
    with client.websocket_connect(f"{API}/telemetry/ws?ticket={ticket}") as socket:
        assert socket.receive_json()["type"] == "hello"
        api_runtime._broadcast({"type": "tick", "tick": 1, "readings": []})
        assert socket.receive_json() == {"type": "tick", "tick": 1, "readings": []}


def test_data_sources_report(client, api_runtime):
    report = client.get(f"{API}/telemetry/sources", headers=login(client, "viewer@meridian.example")).json()
    assert report["stream"]["backend"] == "memory"
    simulated = next(s for s in report["sources"] if s["source"] == "simulated")
    assert simulated["readings"] > 0 and simulated["machines"] >= 18
