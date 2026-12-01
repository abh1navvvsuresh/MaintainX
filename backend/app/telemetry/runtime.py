"""Live telemetry runtime: simulator -> bus -> ingest (persist, detect, alert) -> WebSocket.

The producer and the consumer only meet through the bus, so the simulator can be swapped
for real gateways writing to the same Redis stream without touching the ingest side.

Single-process by design for now: simulator state lives in this API process, so run one
API worker. Multi-worker ingest would move the simulator into its own service.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.database.session import utcnow
from app.models import Alert, Anomaly, Machine, ModelVersion, Prediction, SensorReading
from app.services.machines import equipment_label
from app.telemetry.bus import TelemetryBus
from app.telemetry.features import (
    SENSOR_LABELS,
    SHORT_WINDOW,
    RollingFeatures,
    RuleHit,
    ThresholdRules,
    residuals,
)
from app.telemetry.profiles import SENSOR_KEYS, EquipmentType
from app.telemetry.scoring import OnlineScorer, Score
from app.telemetry.simulator import FAULTS, MachineSim, Simulator

logger = logging.getLogger("maintainx.telemetry")

ORIGIN = "telemetry_runtime"
PREDICTION_EVERY = 6  # steps between stored predictions (one simulated hour)
ANOMALY_COOLDOWN = 6  # steps between stored anomaly rows for one machine
RISK_SUSTAIN = 3  # consecutive high failure-probability readings before a risk alert
# Consecutive anomaly-model flags before a reading counts as anomalous. Measured on healthy
# simulated fleets (108 machines x 800 readings): 3 gave 64 false alert episodes, 6 gave 8,
# 12 gave none. Sudden faults are still caught within 3 readings by the threshold rules.
ANOMALY_SUSTAIN = 12
SETTINGS_REFRESH = 30
RETENTION_EVERY = 600
FAILURE_ALERT_PROBABILITY = 0.70
SIM_MODELS = {"rul": "sim-rul-xgboost", "anomaly": "sim-anomaly-iforest"}

ALERT_TITLES = {
    "temperature_threshold": "Temperature outside expected range",
    "excessive_vibration": "Excessive vibration",
    "pressure_abnormality": "Pressure abnormality",
    "speed_abnormality": "Speed abnormality",
    "high_anomaly_score": "Unusual sensor pattern",
    "critical_failure_risk": "Critical failure risk",
    "machine_failure": "Machine failed and stopped",
}


@dataclass
class MachineState:
    name: str
    organization_id: int
    features: RollingFeatures = field(default_factory=RollingFeatures)
    rules: ThresholdRules = field(default_factory=ThresholdRules)
    last_features: dict[str, float] | None = None
    last_score: Score | None = None
    anomaly_streak: int = 0
    risk_streak: int = 0
    last_anomaly_step: int = -10_000
    failure_announced: bool = False

    def reset(self) -> None:
        self.features.reset()
        self.rules.reset()
        self.last_features = self.last_score = None
        self.anomaly_streak = self.risk_streak = 0
        self.last_anomaly_step, self.failure_announced = -10_000, False


class TelemetryRuntime:
    def __init__(
        self,
        session_factory: Callable[[], Session],
        bus: TelemetryBus,
        *,
        tick_seconds: float = 1.0,
        scorer: OnlineScorer | None = None,
        seed: int = 7,
    ) -> None:
        self._session_factory = session_factory
        self.bus = bus
        self.tick_seconds = tick_seconds
        self.scorer = scorer if scorer is not None else OnlineScorer()
        self.running = False
        self.simulator = Simulator([], seed=seed)
        self.state: dict[str, MachineState] = {}
        self._open_alerts: set[tuple[str, str]] = set()
        self._model_ids: dict[str, int | None] = {}
        self._subscribers: set[asyncio.Queue[dict]] = set()
        self._tasks: list[asyncio.Task] = []
        self._seed = seed
        self.last_event_at: datetime | None = None
        # Called with the ids of newly stored alerts (the agent service starts investigations).
        self.on_alerts: Callable[[list[int]], object] | None = None
        # Detection settings; refreshed from organization settings every SETTINGS_REFRESH ticks.
        self.failure_alert_probability = FAILURE_ALERT_PROBABILITY
        self.anomaly_sustain = ANOMALY_SUSTAIN
        self.retention_days = 14

    # ---------- lifecycle ----------

    def load(self) -> None:
        """Read the simulated fleet from the database. Turbofans are excluded: they
        replay benchmark data and must not be mixed with simulator output."""
        with self._session_factory() as db:
            machines = db.scalars(
                select(Machine).where(Machine.equipment_type != EquipmentType.TURBOFAN.value).order_by(Machine.code)
            ).all()
            self.simulator = Simulator(
                [MachineSim(m.code, m.equipment_type, m.status, machine_id=m.id) for m in machines], seed=self._seed
            )
            self.state = {m.code: MachineState(m.name, m.organization_id) for m in machines}
        self.refresh_settings()
        with self._session_factory() as db:
            open_alerts = db.execute(
                select(Machine.code, Alert.category)
                .join(Machine, Machine.id == Alert.machine_id)
                .where(Alert.status.in_(("open", "acknowledged")))
            ).all()
            self._open_alerts = {(code, category) for code, category in open_alerts}
            self._model_ids = {
                task: db.scalar(
                    select(ModelVersion.id).where(ModelVersion.name == name, ModelVersion.stage == "production")
                    .order_by(ModelVersion.trained_at.desc())
                )
                for task, name in SIM_MODELS.items()
            }

    @property
    def model_scoring(self) -> bool:
        """Model outputs are only stored when both the artifacts and their registry rows exist."""
        return self.scorer.available and all(self._model_ids.get(task) for task in SIM_MODELS)

    async def start(self) -> None:
        self.load()
        self._tasks = [asyncio.create_task(self._produce_loop()), asyncio.create_task(self._consume_loop())]

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await self.bus.close()

    async def _produce_loop(self) -> None:
        while True:
            await asyncio.sleep(self.tick_seconds)
            if not self.running:
                continue
            try:
                await self.produce_once()
            except Exception:  # noqa: BLE001 - keep the loop alive if the bus is briefly unavailable
                logger.exception("telemetry produce failed")
                await asyncio.sleep(2)

    async def _consume_loop(self) -> None:
        while True:
            try:
                for event in await self.bus.consume(timeout=1.0):
                    await self.process(event)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("telemetry ingest failed")
                await asyncio.sleep(2)

    # ---------- produce ----------

    async def produce_once(self) -> dict:
        readings = self.simulator.step()
        event = {
            "tick": self.simulator.step_count,
            "ts": utcnow().isoformat(),
            "readings": [r.as_dict() for r in readings],
        }
        await self.bus.publish(event)
        return event

    async def tick_once(self) -> dict:
        """Produce one step and ingest everything waiting on the bus. Used by tests and
        by the single-step control; the background loops do the same thing continuously."""
        await self.produce_once()
        message: dict = {}
        for event in await self.bus.consume(timeout=0.5):
            message = await self.process(event)
        return message

    # ---------- ingest ----------

    async def process(self, event: dict) -> dict:
        ts = datetime.fromisoformat(event["ts"])
        step = event["tick"]
        operating: list[tuple[dict, MachineState, list[RuleHit]]] = []
        failures: list[dict] = []

        for reading in event["readings"]:
            state = self.state.get(reading["code"])
            sim = self.simulator.machines.get(reading["code"])
            if state is None or sim is None:
                continue
            if reading["stopped"]:
                if sim.failed and not state.failure_announced:
                    state.failure_announced = True
                    failures.append(reading)
                state.last_score = None
                continue
            z = residuals(sim.equipment_type, reading)
            reading["z"] = {k: round(v, 2) for k, v in z.items()}
            state.last_features = state.features.update(z, reading["load_pct"])
            operating.append((reading, state, state.rules.update(z)))

        if self.scorer.available and operating:
            scores = self.scorer.score([state.last_features for _, state, _ in operating])  # type: ignore[misc]
            for (_, state, _), score in zip(operating, scores, strict=True):
                # A model needs a minimally filled window before its output means anything.
                state.last_score = score if len(state.features.window) >= SHORT_WINDOW else None
        store_models = self.model_scoring

        rows: list[object] = []
        alerts: list[dict] = []
        for reading in event["readings"]:
            if reading.get("machine_id") is not None:
                rows.append(SensorReading(
                    machine_id=reading["machine_id"], ts=ts, source="simulated",
                    **{key: reading[key] for key in (*SENSOR_KEYS, "load_pct")},
                ))

        for reading, state, hits in operating:
            code, machine_id, score = reading["code"], reading["machine_id"], state.last_score if store_models else None
            state.anomaly_streak = state.anomaly_streak + 1 if score and score.is_anomaly else 0
            state.risk_streak = state.risk_streak + 1 if score and score.failure_probability >= self.failure_alert_probability else 0
            reading["anomaly"] = bool(hits) or state.anomaly_streak >= self.anomaly_sustain
            if score:
                reading["rul_hours"] = round(score.rul_hours, 1)
                reading["failure_probability"] = round(score.failure_probability, 3)

            if score and step % PREDICTION_EVERY == 0:
                sim = self.simulator.machines[code]
                rows.append(Prediction(
                    machine_id=machine_id, model_version_id=self._model_ids["rul"], ts=ts,
                    rul_hours=round(score.rul_hours, 1), failure_probability=round(score.failure_probability, 4),
                    health_score=round(score.rul_hours / self.scorer.meta["rul_cap_hours"] * 100, 1),
                    shap_values=self.scorer.explain(
                        state.last_features,  # type: ignore[arg-type]
                        {"source": "simulator", "true_rul_hours": round(sim.true_rul_hours or 0, 1), "rul_cap_hours": self.scorer.meta["rul_cap_hours"]},
                    ),
                ))

            if reading["anomaly"] and step - state.last_anomaly_step >= ANOMALY_COOLDOWN:
                state.last_anomaly_step = step
                worst = max(SENSOR_KEYS, key=lambda s: abs(reading["z"][s]))
                description = hits[0].description if hits else (
                    f"Sensor pattern unlike healthy operation; largest deviation is {SENSOR_LABELS[worst].lower()} at {reading['z'][worst]:+.1f} standard deviations"
                )
                rows.append(Anomaly(
                    machine_id=machine_id, ts=ts, sensor=hits[0].sensor if hits else worst, description=description,
                    model_version_id=self._model_ids.get("anomaly") if score and score.is_anomaly else None,
                    score=round(score.anomaly_score, 4) if score and score.is_anomaly else round(abs(reading["z"][worst]), 2),
                ))

            triggers: list[tuple[str, str, str]] = [(hit.category, hit.severity, hit.description) for hit in hits]
            if not hits and state.anomaly_streak >= self.anomaly_sustain:
                triggers.append(("high_anomaly_score", "medium", f"The anomaly model has flagged {self.anomaly_sustain} consecutive readings"))
            if state.risk_streak >= RISK_SUSTAIN:
                triggers.append((
                    "critical_failure_risk", "critical",
                    f"Predicted failure probability {score.failure_probability:.0%}, remaining life about {score.rul_hours:.0f} h",  # type: ignore[union-attr]
                ))
            for category, severity, description in triggers:
                alert = self._new_alert(reading, state, category, severity, description, score)
                if alert:
                    rows.append(alert["row"])
                    alerts.append(alert)

        failed_codes = []
        for reading in failures:
            state = self.state[reading["code"]]
            failed_codes.append(reading["code"])
            alert = self._new_alert(reading, state, "machine_failure", "critical", "Wear reached the failure limit and the machine stopped", None)
            if alert:
                rows.append(alert["row"])
                alerts.append(alert)

        await asyncio.to_thread(self._persist, rows, failed_codes)
        if self.on_alerts and alerts:
            try:
                self.on_alerts([a["row"].id for a in alerts])
            except Exception:  # noqa: BLE001 - an agent problem must never stop ingest
                logger.exception("alert callback failed")
        if step % SETTINGS_REFRESH == 0:
            await asyncio.to_thread(self.refresh_settings)
        if step % RETENTION_EVERY == 0:
            await asyncio.to_thread(self.prune)
        self.last_event_at = ts
        message = {
            "type": "tick", "tick": step, "ts": event["ts"], "running": self.running,
            "readings": [{k: v for k, v in r.items() if k != "machine_id"} for r in event["readings"]],
            "alerts": [{k: v for k, v in a.items() if k != "row"} | {"id": a["row"].id} for a in alerts],
        }
        self._broadcast(message)
        return message

    def _new_alert(self, reading: dict, state: MachineState, category: str, severity: str, description: str, score: Score | None) -> dict | None:
        key = (reading["code"], category)
        if key in self._open_alerts:  # one open alert per machine and category
            return None
        self._open_alerts.add(key)
        title = f"{ALERT_TITLES[category]} on {reading['code']}"
        row = Alert(
            organization_id=state.organization_id, machine_id=reading["machine_id"], category=category,
            severity=severity, status="open", title=title,
            risk_score=round(score.failure_probability, 4) if score else None,
            evidence={
                "origin": ORIGIN,
                "data_source": "simulated",
                "description": description,
                "reading": {key: reading[key] for key in (*SENSOR_KEYS, "load_pct")},
                "residual_sigma": reading.get("z"),
                "prediction": {"rul_hours": round(score.rul_hours, 1), "failure_probability": round(score.failure_probability, 4)} if score else None,
            },
        )
        return {"row": row, "machine_code": reading["code"], "machine_name": state.name, "category": category,
                "severity": severity, "title": title, "description": description}

    def refresh_settings(self) -> None:
        from app.services.settings import get_setting

        org_ids = {state.organization_id for state in self.state.values()}
        if not org_ids:
            return
        org_id = min(org_ids)  # the simulator serves one organization
        with self._session_factory() as db:
            self.failure_alert_probability = get_setting(db, org_id, "detection.failure_alert_probability")
            self.anomaly_sustain = get_setting(db, org_id, "detection.anomaly_sustain")
            self.retention_days = get_setting(db, org_id, "data.telemetry_retention_days")

    def prune(self) -> int:
        """Delete simulated readings older than the retention period. Benchmark replays stay."""
        cutoff = utcnow() - timedelta(days=self.retention_days)
        with self._session_factory() as db:
            deleted = db.execute(delete(SensorReading).where(SensorReading.source == "simulated", SensorReading.ts < cutoff)).rowcount
            db.commit()
        return deleted or 0

    def _persist(self, rows: list[object], failed_codes: list[str]) -> None:
        with self._session_factory() as db:
            db.add_all(rows)
            if failed_codes:
                db.execute(update(Machine).where(Machine.code.in_(failed_codes)).values(status="offline"))
            db.commit()

    # ---------- control ----------

    def reset(self) -> None:
        """Healthy fleet again. Stored telemetry is kept; alerts this runtime raised are resolved."""
        self.simulator.reset()
        for state in self.state.values():
            state.reset()
        with self._session_factory() as db:
            for sim in self.simulator.machines.values():
                db.execute(update(Machine).where(Machine.id == sim.machine_id).values(status=sim.initial_status))
            now = utcnow()
            for alert in db.scalars(select(Alert).where(Alert.status.in_(("open", "acknowledged")))):
                if (alert.evidence or {}).get("origin") == ORIGIN:
                    alert.status, alert.resolved_at, alert.resolution = "resolved", now, "simulation_reset"
            db.commit()
        self.load_open_alerts()
        self._broadcast({"type": "reset"})

    def repair(self, code: str) -> bool:
        """A completed repair restores the simulated machine: no fault, no wear, operating."""
        sim = self.simulator.machines.get(code)
        if sim is None:
            return False
        sim.fault, sim.wear, sim.failed = None, 0.0, False
        sim.status = sim.initial_status if sim.initial_status in ("running", "idle") else "running"
        self.state[code].reset()
        self.load_open_alerts()
        return True

    def load_open_alerts(self) -> None:
        with self._session_factory() as db:
            rows = db.execute(
                select(Machine.code, Alert.category).join(Machine, Machine.id == Alert.machine_id)
                .where(Alert.status.in_(("open", "acknowledged")))
            ).all()
        self._open_alerts = {(code, category) for code, category in rows}

    def status(self) -> dict:
        return {
            "running": self.running,
            "tick_seconds": self.tick_seconds,
            "ticks": self.simulator.step_count,
            "bus_backend": self.bus.backend,
            "model_scoring": self.model_scoring,
            "scorer_status": "loaded" if self.model_scoring else (
                self.scorer.reason if not self.scorer.available else "models are not registered; run: python -m app.ml.pipeline sim"
            ),
            "last_event_at": self.last_event_at,
            "subscribers": len(self._subscribers),
            "faults": [
                {"key": f.key, "label": f.label, "description": f.description, "component": f.component}
                for f in FAULTS.values()
            ],
            "machines": [
                {
                    "code": sim.code,
                    "name": self.state[sim.code].name,
                    "equipment_label": equipment_label(sim.equipment_type),
                    "status": sim.status,
                    "failed": sim.failed,
                    "fault": {"key": sim.fault.key, "label": FAULTS[sim.fault.key].label, "severity": sim.fault.severity,
                              "strength": round(sim.fault.strength, 3)} if sim.fault else None,
                    # Simulator ground truth. A real plant never has these; they are shown
                    # in the control panel so predictions can be compared against them.
                    "true_wear": round(sim.wear, 4),
                    "true_rul_hours": None if sim.true_rul_hours is None else round(sim.true_rul_hours, 1),
                    "load_setpoint": sim.load_setpoint,
                    "temperature_offset": sim.temperature_offset,
                }
                for sim in self.simulator.machines.values()
            ],
        }

    # ---------- fan-out ----------

    def subscribe(self) -> asyncio.Queue[dict]:
        queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=50)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[dict]) -> None:
        self._subscribers.discard(queue)

    def _broadcast(self, message: dict) -> None:
        for queue in self._subscribers:
            if queue.full():  # a slow client loses old frames, never blocks ingest
                queue.get_nowait()
            queue.put_nowait(message)
