"""Normal operating envelopes per equipment type.

These are illustrative engineering ranges used to generate SIMULATED telemetry. They are
not taken from any manufacturer's datasheet. The seed script and the Phase 3 live
simulator both read from here so they stay consistent.
"""

from dataclasses import dataclass
from enum import StrEnum


class EquipmentType(StrEnum):
    PUMP = "pump"
    TURBOFAN = "turbofan_engine"
    MOTOR = "electric_motor"
    BEARING = "bearing_assembly"
    COMPRESSOR = "compressor"
    FAN = "industrial_fan"
    GENERATOR = "generator"


@dataclass(frozen=True)
class SensorRange:
    mean: float
    noise: float  # standard deviation of normal operation


@dataclass(frozen=True)
class EquipmentProfile:
    label: str
    temperature_c: SensorRange
    vibration_mm_s: SensorRange
    pressure_bar: SensorRange
    speed_rpm: SensorRange
    load_pct: SensorRange
    component_categories: tuple[str, ...]


PROFILES: dict[EquipmentType, EquipmentProfile] = {
    EquipmentType.PUMP: EquipmentProfile(
        "Industrial pump",
        SensorRange(62, 2.0), SensorRange(2.4, 0.25), SensorRange(8.5, 0.3),
        SensorRange(1480, 12), SensorRange(72, 5),
        ("bearing", "mechanical_seal", "impeller", "coupling"),
    ),
    EquipmentType.TURBOFAN: EquipmentProfile(
        "Turbofan engine",
        SensorRange(520, 9.0), SensorRange(4.8, 0.4), SensorRange(28.0, 0.9),
        SensorRange(9050, 60), SensorRange(84, 4),
        ("hp_compressor", "hp_turbine", "fan", "combustor"),
    ),
    EquipmentType.MOTOR: EquipmentProfile(
        "Electric motor",
        SensorRange(71, 2.5), SensorRange(1.8, 0.2), SensorRange(1.0, 0.02),
        SensorRange(1765, 8), SensorRange(68, 6),
        ("bearing", "stator_winding", "rotor", "cooling_fan"),
    ),
    EquipmentType.BEARING: EquipmentProfile(
        "Bearing assembly",
        SensorRange(48, 1.8), SensorRange(1.2, 0.15), SensorRange(2.2, 0.08),
        SensorRange(2000, 15), SensorRange(60, 5),
        ("inner_race", "outer_race", "rolling_element", "cage"),
    ),
    EquipmentType.COMPRESSOR: EquipmentProfile(
        "Compressor",
        SensorRange(88, 3.0), SensorRange(3.1, 0.3), SensorRange(11.5, 0.4),
        SensorRange(2960, 20), SensorRange(78, 5),
        ("valve", "piston_ring", "bearing", "intercooler"),
    ),
    EquipmentType.FAN: EquipmentProfile(
        "Industrial fan",
        SensorRange(44, 1.5), SensorRange(2.0, 0.22), SensorRange(1.05, 0.02),
        SensorRange(980, 10), SensorRange(65, 6),
        ("bearing", "blade", "belt_drive", "shaft"),
    ),
    EquipmentType.GENERATOR: EquipmentProfile(
        "Generator",
        SensorRange(79, 2.8), SensorRange(2.6, 0.25), SensorRange(4.2, 0.15),
        SensorRange(1500, 6), SensorRange(74, 7),
        ("bearing", "avr", "stator_winding", "cooling_system"),
    ),
}


# How strongly each sensor follows load: expected = mean * (1 + coupling * (load / nominal - 1)).
# Shared by the seed, the live simulator and the detection features, so "expected value
# at this load" means the same thing everywhere.
COUPLING: dict[str, float] = {
    "temperature_c": 0.25,
    "vibration_mm_s": 0.35,
    "pressure_bar": 0.15,
    "speed_rpm": 0.5,
}
SENSOR_KEYS: tuple[str, ...] = tuple(COUPLING)
SIMULATED_MINUTES_PER_READING = 10  # one reading represents ten minutes of operation


def expected_value(profile: EquipmentProfile, sensor: str, load_pct: float) -> float:
    """Healthy expected reading of `sensor` at the given load."""
    base: SensorRange = getattr(profile, sensor)
    return base.mean * (1 + COUPLING[sensor] * (load_pct / profile.load_pct.mean - 1))
