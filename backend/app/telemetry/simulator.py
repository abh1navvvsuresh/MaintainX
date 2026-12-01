"""Telemetry simulator: normal operation, gradual wear and injectable faults.

Pure Python with no database or network access, so the same class drives the live
service, the offline training-data generator and the tests. Everything it emits is
SIMULATED and is labelled source="simulated" downstream.

Time model: one step produces one reading per machine and represents
SIMULATED_MINUTES_PER_READING minutes of operation, however fast steps are played.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from app.telemetry.profiles import (
    PROFILES,
    SIMULATED_MINUTES_PER_READING,
    EquipmentProfile,
    EquipmentType,
    expected_value,
)


@dataclass(frozen=True)
class FaultSpec:
    key: str
    label: str
    description: str
    ramp_steps: int  # steps for the effect to reach full strength (1 = sudden)
    component: str  # the component category this fault mode implicates


FAULTS: dict[str, FaultSpec] = {
    spec.key: spec
    for spec in (
        FaultSpec("bearing_wear", "Accelerated bearing wear", "Wear accumulates quickly; vibration and temperature climb until the machine fails.", 1, "bearing"),
        FaultSpec("imbalance", "Rotor imbalance", "Sudden step increase in vibration.", 3, "rotor"),
        FaultSpec("overheating", "Overheating", "Temperature ramps up, as with a blocked cooling path.", 24, "cooling_system"),
        FaultSpec("pressure_leak", "Pressure leak", "Discharge pressure falls away, as with a failed seal or valve.", 12, "seal"),
        FaultSpec("speed_drop", "Speed loss", "Shaft speed and load sag, as with a slipping drive.", 6, "drive"),
    )
}

WEAR_PER_STEP_AT_FULL_SEVERITY = 0.006  # bearing_wear at severity 1 fails in about 170 steps


@dataclass
class ActiveFault:
    key: str
    severity: float  # 0-1
    steps_active: int = 0

    @property
    def strength(self) -> float:
        """Current effect size in [0, severity], ramping in over the fault's ramp time."""
        return self.severity * min(1.0, (self.steps_active + 1) / FAULTS[self.key].ramp_steps)


@dataclass
class MachineSim:
    code: str
    equipment_type: str
    status: str  # running | idle | maintenance | offline
    machine_id: int | None = None
    wear: float = 0.0  # 0 = new, 1 = failed. Ground truth; not observable in reality.
    base_wear_rate: float = 4e-5
    fault: ActiveFault | None = None
    load_setpoint: float | None = None  # percent; None = follow the daily cycle
    temperature_offset: float = 0.0  # deg C added by the operator (ambient change)
    phase: float = 0.0
    unit_offset: float = 0.0  # unit-to-unit bias, in noise sigmas
    failed: bool = False
    initial_status: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        self.initial_status = self.initial_status or self.status

    @property
    def profile(self) -> EquipmentProfile:
        return PROFILES[EquipmentType(self.equipment_type)]

    @property
    def wear_rate(self) -> float:
        boost = self.fault.severity * WEAR_PER_STEP_AT_FULL_SEVERITY if self.fault and self.fault.key == "bearing_wear" else 0.0
        return self.base_wear_rate + boost

    @property
    def true_rul_hours(self) -> float | None:
        """Ground-truth remaining life at the current wear rate."""
        if self.failed:
            return 0.0
        if self.status in ("offline", "maintenance"):
            return None
        return (1.0 - self.wear) / self.wear_rate * SIMULATED_MINUTES_PER_READING / 60


@dataclass(frozen=True)
class SimReading:
    code: str
    machine_id: int | None
    temperature_c: float
    vibration_mm_s: float
    pressure_bar: float
    speed_rpm: float
    load_pct: float
    stopped: bool  # not operating: values are ambient, not a fault signature

    def as_dict(self) -> dict:
        return {
            "code": self.code, "machine_id": self.machine_id, "temperature_c": self.temperature_c,
            "vibration_mm_s": self.vibration_mm_s, "pressure_bar": self.pressure_bar,
            "speed_rpm": self.speed_rpm, "load_pct": self.load_pct, "stopped": self.stopped,
        }


class Simulator:
    def __init__(self, machines: list[MachineSim], seed: int = 7) -> None:
        self.rng = random.Random(seed)
        self.machines = {m.code: m for m in machines}
        self.step_count = 0
        for m in machines:
            m.phase = self.rng.uniform(0, math.tau)
            m.unit_offset = self.rng.uniform(-1.0, 1.0)
            m.base_wear_rate = self.rng.uniform(2e-5, 6e-5)

    # ---------- control ----------

    def inject_fault(self, code: str, key: str, severity: float) -> None:
        if key not in FAULTS:
            raise KeyError(key)
        machine = self.machines[code]
        if machine.failed or machine.status in ("offline", "maintenance"):
            raise ValueError("Cannot inject a fault into a machine that is not operating")
        machine.fault = ActiveFault(key, max(0.05, min(1.0, severity)))

    def clear_fault(self, code: str) -> None:
        self.machines[code].fault = None

    def reset(self) -> None:
        """Back to a healthy fleet: no wear, no faults, original operating states."""
        self.step_count = 0
        for m in self.machines.values():
            m.wear, m.fault, m.failed = 0.0, None, False
            m.load_setpoint, m.temperature_offset = None, 0.0
            m.status = m.initial_status

    # ---------- generation ----------

    def step(self) -> list[SimReading]:
        self.step_count += 1
        return [self._read(m) for m in self.machines.values()]

    def _read(self, m: MachineSim) -> SimReading:
        rng, profile = self.rng, m.profile
        if m.failed or m.status in ("offline", "maintenance"):
            return SimReading(
                m.code, m.machine_id, round(rng.gauss(29, 0.6), 2), 0.0,
                round(max(0.0, rng.gauss(1.0, 0.01)), 3), 0.0, 0.0, stopped=True,
            )

        m.wear = min(1.0, m.wear + m.wear_rate)
        if m.fault:
            m.fault.steps_active += 1
        strength = {key: (m.fault.strength if m.fault and m.fault.key == key else 0.0) for key in FAULTS}

        minutes = self.step_count * SIMULATED_MINUTES_PER_READING
        cycle = math.sin(math.tau * minutes / 1440 + m.phase)
        duty = 0.35 if m.status == "idle" else 1.0
        nominal = m.load_setpoint if m.load_setpoint is not None else (profile.load_pct.mean + 6 * cycle) * duty
        load = max(0.0, nominal * (1 - 0.2 * strength["speed_drop"]) + rng.gauss(0, profile.load_pct.noise * 0.4))

        w2 = m.wear**2

        def healthy(name: str, noise_gain: float = 1.0) -> float:
            base = getattr(profile, name)
            return expected_value(profile, name, load) + m.unit_offset * base.noise + rng.gauss(0, base.noise * noise_gain)

        temperature = (
            healthy("temperature_c") + m.temperature_offset
            + profile.temperature_c.mean * (0.12 * w2 + 0.35 * strength["overheating"])
        )
        vibration = healthy("vibration_mm_s", 1 + 2 * m.wear) * (1 + 3.0 * w2) * (1 + 2.5 * strength["imbalance"])
        pressure = healthy("pressure_bar") * (1 - 0.10 * w2) * (1 - 0.45 * strength["pressure_leak"])
        speed = healthy("speed_rpm") * (1 - 0.30 * strength["speed_drop"])

        if m.wear >= 1.0:
            m.failed, m.status = True, "offline"

        return SimReading(
            m.code, m.machine_id, round(temperature, 2), round(max(0.0, vibration), 3),
            round(max(0.0, pressure), 3), round(max(0.0, speed), 1), round(min(110.0, load), 1), stopped=False,
        )
