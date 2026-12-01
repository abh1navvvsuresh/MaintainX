"""Seed the demo organization.

    python -m app.seed            # seed if empty
    python -m app.seed --reset    # wipe all tables and seed again

Everything created here is SIMULATED demo data: telemetry and maintenance rows carry
source="simulated". No model predictions, alerts or AI diagnoses are seeded: those only
exist once trained models and the agent workflow produce them (Phases 2 and 5).
"""

import argparse
import math
import random
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import Role, hash_password
from app.database.session import Base, SessionLocal, engine, utcnow
from app.models import (
    Component,
    Facility,
    Machine,
    MaintenanceRecord,
    Organization,
    SensorReading,
    SparePart,
    Technician,
    User,
)
from app.telemetry.profiles import PROFILES, EquipmentType, expected_value

RNG_SEED = 20261112
TELEMETRY_HOURS = 48
TELEMETRY_STEP_MINUTES = 10

FACILITIES = [
    ("PNE", "Pune Manufacturing Plant", "Pune", "India", "Asia/Kolkata"),
    ("CHN", "Chennai Power Station", "Chennai", "India", "Asia/Kolkata"),
    ("NGP", "Nagpur Fleet Depot", "Nagpur", "India", "Asia/Kolkata"),
]

USERS = [
    ("admin@meridian.example", "Asha Raman", Role.ADMIN),
    ("ops@meridian.example", "Vikram Desai", Role.OPS_MANAGER),
    ("engineer@meridian.example", "Neha Kulkarni", Role.ENGINEER),
    ("technician@meridian.example", "Imran Shaikh", Role.TECHNICIAN),
    ("viewer@meridian.example", "Priya Menon", Role.VIEWER),
]

# Manufacturer and model names are fictional.
# (code, name, type, manufacturer, model, facility, location, criticality, status)
P, T, M, B, C, F, G = (
    EquipmentType.PUMP, EquipmentType.TURBOFAN, EquipmentType.MOTOR, EquipmentType.BEARING,
    EquipmentType.COMPRESSOR, EquipmentType.FAN, EquipmentType.GENERATOR,
)
MACHINES = [
    ("P-101", "Cooling Water Pump A", P, "Halvorsen Flow", "HF-CW250", "PNE", "Utilities Bay 1", "high", "running"),
    ("P-102", "Cooling Water Pump B", P, "Halvorsen Flow", "HF-CW250", "PNE", "Utilities Bay 1", "medium", "idle"),
    ("P-104", "Boiler Feed Pump", P, "Halvorsen Flow", "HF-BF400", "CHN", "Boiler House", "high", "running"),
    ("P-107", "Slurry Transfer Pump", P, "Kestrel Hydraulics", "KH-ST90", "PNE", "Line 3", "medium", "running"),
    ("M-201", "Conveyor Drive Motor 1", M, "Voltaris Drives", "VD-75K", "PNE", "Line 1", "medium", "running"),
    ("M-202", "Conveyor Drive Motor 2", M, "Voltaris Drives", "VD-75K", "PNE", "Line 2", "medium", "running"),
    ("M-205", "Extruder Main Motor", M, "Voltaris Drives", "VD-160K", "PNE", "Line 3", "high", "running"),
    ("M-210", "Crusher Motor", M, "Arclight Electric", "AE-220M", "NGP", "Workshop 2", "low", "offline"),
    ("C-102", "Instrument Air Compressor", C, "Brenner Pneumatics", "BP-R55", "PNE", "Compressor Room", "high", "running"),
    ("C-103", "Process Air Compressor", C, "Brenner Pneumatics", "BP-R110", "PNE", "Compressor Room", "high", "running"),
    ("C-110", "Depot Service Compressor", C, "Brenner Pneumatics", "BP-R37", "NGP", "Service Bay", "low", "running"),
    ("F-301", "Induced Draft Fan", F, "Aerovane Systems", "AV-ID1800", "CHN", "Boiler House", "high", "running"),
    ("F-302", "Forced Draft Fan", F, "Aerovane Systems", "AV-FD1600", "CHN", "Boiler House", "high", "running"),
    ("F-310", "Paint Booth Exhaust Fan", F, "Aerovane Systems", "AV-EX900", "PNE", "Paint Shop", "low", "maintenance"),
    ("G-401", "Standby Diesel Generator", G, "Tessera Power", "TP-DG1250", "CHN", "Generator Hall", "high", "idle"),
    ("G-402", "Gas Turbine Generator", G, "Tessera Power", "TP-GT5000", "CHN", "Generator Hall", "high", "running"),
    ("B-501", "Rolling Mill Bearing Set", B, "Corvane Bearings", "CB-SR240", "PNE", "Line 4", "medium", "running"),
    ("B-502", "Kiln Support Bearing", B, "Corvane Bearings", "CB-KS410", "PNE", "Kiln Area", "medium", "running"),
    ("T-601", "Test Cell Turbofan 1", T, "Skylance Propulsion", "SP-TF34", "NGP", "Engine Test Cell A", "high", "running"),
    ("T-602", "Test Cell Turbofan 2", T, "Skylance Propulsion", "SP-TF34", "NGP", "Engine Test Cell B", "high", "running"),
    ("T-603", "Test Cell Turbofan 3", T, "Skylance Propulsion", "SP-TF34", "NGP", "Engine Test Cell C", "high", "running"),
    ("T-604", "Test Cell Turbofan 4", T, "Skylance Propulsion", "SP-TF34", "NGP", "Engine Test Cell D", "high", "running"),
    ("T-605", "Overhaul Shop Turbofan 5", T, "Skylance Propulsion", "SP-TF40", "NGP", "Overhaul Bay 1", "medium", "running"),
    ("T-606", "Overhaul Shop Turbofan 6", T, "Skylance Propulsion", "SP-TF40", "NGP", "Overhaul Bay 2", "medium", "running"),
]

TECHNICIANS = [
    ("Imran Shaikh", "Rotating equipment", "day", "PNE"),
    ("Kavita Joshi", "Electrical", "day", "PNE"),
    ("Rahul Nair", "Hydraulics and pneumatics", "night", "PNE"),
    ("Sunita Rao", "Turbomachinery", "day", "CHN"),
    ("Arjun Pillai", "Electrical", "night", "CHN"),
    ("Deepak Verma", "Engines", "day", "NGP"),
]

SPARE_PARTS = [
    ("BRG-6312", "Deep groove ball bearing 6312", "bearing", [P, M, F], 14, 6, 2100.0, 5),
    ("BRG-22220", "Spherical roller bearing 22220", "bearing", [B, F, G], 4, 4, 11800.0, 12),
    ("SEAL-MS45", "Mechanical seal 45 mm", "mechanical_seal", [P], 6, 3, 8600.0, 10),
    ("IMP-CW250", "Impeller for HF-CW250", "impeller", [P], 1, 1, 42500.0, 28),
    ("CPL-J110", "Jaw coupling insert 110", "coupling", [P, M, C], 9, 4, 950.0, 4),
    ("VLV-BP55", "Suction valve kit BP-R55", "valve", [C], 3, 2, 15200.0, 14),
    ("RNG-BP110", "Piston ring set BP-R110", "piston_ring", [C], 2, 2, 9800.0, 14),
    ("FAN-CF75", "Motor cooling fan 75 kW", "cooling_fan", [M], 5, 2, 1750.0, 7),
    ("BLT-SPB", "V-belt SPB 2500", "belt_drive", [F], 18, 8, 640.0, 3),
    ("BLD-ID18", "ID fan blade segment", "blade", [F], 0, 2, 27400.0, 30),
    ("AVR-TP12", "Automatic voltage regulator", "avr", [G], 1, 1, 38900.0, 21),
    ("FLT-OIL", "Lube oil filter element", "filter", [P, C, G, T], 22, 10, 780.0, 3),
    ("GRS-EP2", "EP2 bearing grease 18 kg", "lubricant", [P, M, B, F, G], 7, 3, 4300.0, 5),
    ("SNS-VIB", "Accelerometer 100 mV/g", "sensor", [P, M, B, C, F, G, T], 6, 4, 6900.0, 9),
]

MAINTENANCE_SUMMARIES = {
    "preventive": [
        "Scheduled lubrication, alignment check and visual inspection",
        "Routine service: filters replaced, fasteners torqued, guards checked",
        "Planned shutdown service with vibration baseline measurement",
    ],
    "inspection": [
        "Thermography and vibration route inspection, no action required",
        "Borescope and oil sample inspection, results within limits",
    ],
    "corrective": [
        "Replaced worn {component} after elevated vibration was reported",
        "Repaired {component} fault found during operator rounds",
        "Unplanned stop: {component} replaced and unit returned to service",
    ],
}


def _reset() -> None:
    """Empty every table. The schema itself is owned by Alembic and is left alone."""
    with engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(table.delete())


def _simulate_readings(rng: random.Random, machine: Machine, now) -> list[SensorReading]:  # type: ignore[no-untyped-def]
    """Generate normal-operation telemetry with a daily load cycle and sensor noise."""
    profile = PROFILES[EquipmentType(machine.equipment_type)]
    steps = TELEMETRY_HOURS * 60 // TELEMETRY_STEP_MINUTES
    start = now.replace(second=0, microsecond=0) - timedelta(minutes=steps * TELEMETRY_STEP_MINUTES)
    phase = rng.uniform(0, math.tau)
    offset = rng.uniform(-1.0, 1.0)  # unit-to-unit variation, in noise sigmas
    rows = []
    for i in range(1, steps + 1):
        ts = start + timedelta(minutes=i * TELEMETRY_STEP_MINUTES)
        if machine.status in ("offline", "maintenance"):
            # Stopped machine: ambient temperature, no motion.
            rows.append(SensorReading(
                machine_id=machine.id, ts=ts, source="simulated",
                temperature_c=round(rng.gauss(29, 0.6), 2), vibration_mm_s=0.0,
                pressure_bar=round(max(0.0, rng.gauss(1.0, 0.01)), 3), speed_rpm=0.0, load_pct=0.0,
            ))
            continue
        cycle = math.sin(math.tau * (ts.hour * 60 + ts.minute) / 1440 + phase)
        duty = 0.35 if machine.status == "idle" else 1.0
        load = max(0.0, (profile.load_pct.mean + 6 * cycle) * duty + rng.gauss(0, profile.load_pct.noise * 0.4))

        def sensor(name: str, load: float = load) -> float:
            base = getattr(profile, name)
            return expected_value(profile, name, load) + offset * base.noise + rng.gauss(0, base.noise)

        rows.append(SensorReading(
            machine_id=machine.id, ts=ts, source="simulated",
            temperature_c=round(sensor("temperature_c"), 2),
            vibration_mm_s=round(max(0.0, sensor("vibration_mm_s")), 3),
            pressure_bar=round(max(0.0, sensor("pressure_bar")), 3),
            speed_rpm=round(max(0.0, sensor("speed_rpm")), 1),
            load_pct=round(min(100.0, load), 1),
        ))
    return rows


def _simulate_maintenance(rng: random.Random, machine: Machine, technician_ids: list[int], now) -> list[MaintenanceRecord]:  # type: ignore[no-untyped-def]
    profile = PROFILES[EquipmentType(machine.equipment_type)]
    records = []
    days_back = rng.randint(8, machine.maintenance_interval_days + 25)
    for _ in range(rng.randint(3, 5)):
        kind = rng.choices(["preventive", "inspection", "corrective"], weights=[5, 3, 2])[0]
        component = rng.choice(profile.component_categories)
        summary = rng.choice(MAINTENANCE_SUMMARIES[kind]).format(component=component.replace("_", " "))
        downtime = {"preventive": rng.uniform(2, 6), "inspection": rng.uniform(0, 1.5), "corrective": rng.uniform(5, 30)}[kind]
        cost = {"preventive": rng.uniform(8, 30), "inspection": rng.uniform(3, 10), "corrective": rng.uniform(40, 260)}[kind] * 1000
        records.append(MaintenanceRecord(
            machine_id=machine.id,
            technician_id=rng.choice(technician_ids),
            performed_at=now - timedelta(days=days_back, hours=rng.randint(0, 9)),
            kind=kind,
            component_category=component if kind == "corrective" else None,
            summary=summary,
            replaced_components=[component] if kind == "corrective" else [],
            downtime_hours=round(downtime, 1),
            cost=round(cost, 2),
            outcome="resolved",
            source="simulated",
        ))
        days_back += rng.randint(35, 110)
    return records


def seed(db: Session, demo_password: str) -> dict[str, int]:
    rng = random.Random(RNG_SEED)
    now = utcnow()

    org = Organization(name="Meridian Industrial Group", slug="meridian", industry="Manufacturing and power")
    db.add(org)
    db.flush()

    facilities = {}
    for code, name, city, country, tz in FACILITIES:
        facilities[code] = Facility(organization_id=org.id, code=code, name=name, city=city, country=country, timezone=tz)
    db.add_all(facilities.values())

    password_hash = hash_password(demo_password)
    users = [
        User(organization_id=org.id, email=email, full_name=name, role=role.value, password_hash=password_hash)
        for email, name, role in USERS
    ]
    db.add_all(users)
    db.flush()

    technicians = [
        Technician(organization_id=org.id, facility_id=facilities[fac].id, full_name=name, specialty=spec, shift=shift)
        for name, spec, shift, fac in TECHNICIANS
    ]
    technicians[0].user_id = next(u.id for u in users if u.role == Role.TECHNICIAN.value)
    db.add_all(technicians)

    db.add_all(
        SparePart(
            organization_id=org.id, part_number=pn, name=name, category=cat,
            compatible_equipment_types=[t.value for t in types],
            quantity_on_hand=qty, reorder_level=reorder, unit_cost=cost, lead_time_days=lead,
        )
        for pn, name, cat, types, qty, reorder, cost, lead in SPARE_PARTS
    )
    db.flush()
    technician_ids = [t.id for t in technicians]

    counts = {"machines": 0, "components": 0, "readings": 0, "maintenance_records": 0}
    for code, name, etype, maker, model, fac, location, criticality, status in MACHINES:
        installed = (now - timedelta(days=rng.randint(500, 3200))).date()
        machine = Machine(
            organization_id=org.id, facility_id=facilities[fac].id, code=code, name=name,
            equipment_type=etype.value, manufacturer=maker, model=model,
            serial_number=f"{model.replace('-', '')}-{rng.randint(10000, 99999)}",
            location=location, criticality=criticality, status=status, installed_on=installed,
            maintenance_interval_days=rng.choice([60, 90, 120, 180]),
        )
        db.add(machine)
        db.flush()

        for category in PROFILES[etype].component_categories:
            db.add(Component(
                machine_id=machine.id, name=category.replace("_", " ").title(), category=category,
                part_number=f"{code}-{category[:3].upper()}",
                installed_on=installed, expected_life_hours=rng.choice([8000, 16000, 24000, 40000]),
            ))
            counts["components"] += 1

        records = _simulate_maintenance(rng, machine, technician_ids, now)
        db.add_all(records)
        last_service = max(r.performed_at for r in records)
        machine.next_maintenance_due = (last_service + timedelta(days=machine.maintenance_interval_days)).date()

        readings = _simulate_readings(rng, machine, now)
        db.add_all(readings)
        counts["machines"] += 1
        counts["maintenance_records"] += len(records)
        counts["readings"] += len(readings)

    db.commit()
    return counts | {"users": len(users), "facilities": len(facilities), "technicians": len(technicians), "spare_parts": len(SPARE_PARTS)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--reset", action="store_true", help="drop all tables and reseed")
    args = parser.parse_args()

    password = get_settings().demo_user_password
    if not password:
        raise SystemExit("Set DEMO_USER_PASSWORD in backend/.env (see .env.example) before seeding.")

    if args.reset:
        _reset()
    with SessionLocal() as db:
        if db.scalar(select(Organization.id).limit(1)) is not None:
            print("Database already seeded. Use --reset to wipe and reseed.")
            return
        counts = seed(db, password)
    print("Seeded demo data (all simulated):")
    for key, value in counts.items():
        print(f"  {key:>20}: {value}")
    print("Demo accounts:", ", ".join(email for email, _, _ in USERS))


if __name__ == "__main__":
    main()
