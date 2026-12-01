"""Demonstration knowledge-base corpus.

    python -m app.rag.corpus        # writes backend/knowledge/*.{md,pdf,docx,txt}

IMPORTANT: these documents are written for this project. The manufacturers and models
are fictional, and the numbers are derived from the same equipment profiles the simulator
uses (app.telemetry.profiles), so manuals, telemetry and alarm thresholds agree with each
other. They are not real manufacturer documentation and every file says so.

Each document is a list of blocks rendered to Markdown, PDF (with real tables) or DOCX, so
the ingestion pipeline is exercised on all three formats.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from app.core.config import BACKEND_DIR
from app.telemetry.features import RULE_SIGMA
from app.telemetry.profiles import PROFILES, EquipmentType

KNOWLEDGE_DIR = BACKEND_DIR / "knowledge"
DISCLAIMER = (
    "Demonstration document written for the MaintainX AI project. The manufacturer and model are fictional; "
    "do not use for real equipment."
)

Block = tuple[str, object]  # ("h1" | "h2" | "p" | "ul" | "ol" | "table", content)


@dataclass
class CorpusDocument:
    filename: str
    title: str
    doc_type: str  # manual | fault_codes | safety | guideline
    version: str
    blocks: list[Block]
    equipment_type: str | None = None
    equipment_model: str | None = None
    extra: dict = field(default_factory=dict)


@dataclass(frozen=True)
class TypeInfo:
    maker: str
    series: str
    models: str
    fmt: str  # output format for this manual
    bearing_part: str
    bearing_hours: float
    cooling: str  # what overheating usually traces to
    pressure_part: str  # component behind a pressure loss
    pressure_part_no: str
    drive: str  # what a speed loss usually traces to
    imbalance_cause: str
    pm_days: int


TYPES: dict[EquipmentType, TypeInfo] = {
    EquipmentType.PUMP: TypeInfo("Halvorsen Flow", "HF-series centrifugal pump", "HF-CW250, HF-BF400", "pdf", "BRG-6312", 6.0,
                                 "a blocked seal-flush line or low suction flow", "mechanical seal", "SEAL-MS45",
                                 "a worn jaw coupling insert (CPL-J110)", "impeller erosion or debris lodged in a vane", 90),
    EquipmentType.MOTOR: TypeInfo("Voltaris Drives", "VD-series induction motor", "VD-75K, VD-160K", "docx", "BRG-6312", 5.0,
                                  "a failed or clogged cooling fan (FAN-CF75)", "terminal box gasket", "n/a",
                                  "supply voltage sag or a failing drive output stage", "a thrown balance weight or rotor bar damage", 120),
    EquipmentType.COMPRESSOR: TypeInfo("Brenner Pneumatics", "BP-R rotary compressor", "BP-R37, BP-R55, BP-R110", "md", "BRG-22220", 8.0,
                                       "a fouled intercooler or low oil level", "suction valve", "VLV-BP55",
                                       "belt slip or a worn coupling insert (CPL-J110)", "rotor fouling from oil carry-over", 90),
    EquipmentType.FAN: TypeInfo("Aerovane Systems", "AV-series industrial fan", "AV-ID1800, AV-FD1600, AV-EX900", "md", "BRG-22220", 7.0,
                                "bearing housing grease breakdown or hot process gas ingress", "inlet duct expansion joint", "n/a",
                                "V-belt wear or loss of tension (BLT-SPB)", "dust build-up on the blades or a lost blade segment (BLD-ID18)", 60),
    EquipmentType.GENERATOR: TypeInfo("Tessera Power", "TP-series generator set", "TP-DG1250, TP-GT5000", "md", "BRG-22220", 10.0,
                                      "a blocked radiator or failed coolant pump", "lube oil filter housing seal", "FLT-OIL",
                                      "governor hunting or fuel starvation", "coupling misalignment after a hot restart", 180),
    EquipmentType.BEARING: TypeInfo("Corvane Bearings", "CB-series bearing assembly", "CB-SR240, CB-KS410", "md", "BRG-22220", 9.0,
                                    "grease starvation or over-greasing", "labyrinth seal", "n/a",
                                    "drive-side slip upstream of the supported shaft", "uneven roll or shell loading", 120),
}

FAULT_TITLES = {
    "bearing_wear": "Rising vibration with rising temperature",
    "imbalance": "Sudden step increase in vibration",
    "overheating": "Temperature climbing at normal vibration",
    "pressure_leak": "Loss of discharge pressure",
    "speed_drop": "Loss of shaft speed and load",
}


def _limit(base, sigma: float) -> str:  # type: ignore[no-untyped-def]
    return f"{base.mean + sigma * base.noise:.1f}"


def _manual(etype: EquipmentType) -> CorpusDocument:
    profile, info = PROFILES[etype], TYPES[etype]
    t, v, p, s = profile.temperature_c, profile.vibration_mm_s, profile.pressure_bar, profile.speed_rpm
    code = etype.name[0]
    blocks: list[Block] = [
        ("h1", f"{info.maker} {info.series}: Operation and Maintenance Manual"),
        ("p", DISCLAIMER),
        ("h2", "1. Scope"),
        ("p", f"This manual covers models {info.models}. It gives nominal operating values, alarm limits, "
              "troubleshooting by symptom, maintenance procedures and the spare parts needed for them."),
        ("h2", "2. Technical specifications"),
        ("p", "Nominal values at rated load. Readings move with load; compare against the expected value for the current load, not a fixed number."),
        ("table", [["Parameter", "Nominal", "Normal variation", "Unit"],
                   ["Casing temperature", f"{t.mean:.0f}", f"± {2 * t.noise:.1f}", "°C"],
                   ["Vibration velocity (RMS)", f"{v.mean:.1f}", f"± {2 * v.noise:.2f}", "mm/s"],
                   ["Discharge pressure", f"{p.mean:.1f}", f"± {2 * p.noise:.2f}", "bar"],
                   ["Shaft speed", f"{s.mean:.0f}", f"± {2 * s.noise:.0f}", "rpm"],
                   ["Rated load", f"{profile.load_pct.mean:.0f}", f"± {profile.load_pct.noise:.0f}", "%"]]),
        ("h2", "3. Alarm and trip limits"),
        ("p", f"Raise an alert when a reading stays beyond the alert limit for three consecutive readings. "
              f"Alert limits sit {RULE_SIGMA:.0f} standard deviations from the expected value; stop the machine at the trip limit."),
        ("table", [["Parameter", "Alert limit", "Trip limit", "Unit"],
                   ["Casing temperature (high)", _limit(t, RULE_SIGMA), _limit(t, 15), "°C"],
                   ["Vibration velocity (high)", _limit(v, RULE_SIGMA), _limit(v, 15), "mm/s"],
                   ["Discharge pressure (low)", _limit(p, -RULE_SIGMA), _limit(p, -15), "bar"],
                   ["Shaft speed (low)", _limit(s, -RULE_SIGMA), _limit(s, -15), "rpm"]]),
        ("h2", "4. Vibration severity guide"),
        ("table", [["Zone", "Vibration velocity", "Meaning", "Action"],
                   ["A", f"up to {v.mean * 1.3:.1f} mm/s", "Newly commissioned condition", "None"],
                   ["B", f"{v.mean * 1.3:.1f} to {v.mean * 1.8:.1f} mm/s", "Acceptable for long-term operation", "Trend monthly"],
                   ["C", f"{v.mean * 1.8:.1f} to {v.mean * 2.8:.1f} mm/s", "Not acceptable for continuous operation", "Plan repair within 7 days"],
                   ["D", f"above {v.mean * 2.8:.1f} mm/s", "Damage is likely", "Stop and repair"]]),
        ("h2", "5. Troubleshooting by symptom"),
        ("h2", f"5.1 {FAULT_TITLES['bearing_wear']}"),
        ("p", "Vibration and casing temperature both trend upward over hours, and vibration becomes erratic. Pressure sags slightly. "
              f"This is the signature of bearing wear. Typical causes are lubricant breakdown, contamination or misalignment. "
              f"Confirm with a bearing-housing temperature check and an envelope spectrum if available. "
              f"Corrective action: replace the bearing using procedure MP-01. Fault code {code}-BRG-01."),
        ("h2", f"5.2 {FAULT_TITLES['imbalance']}"),
        ("p", f"Vibration steps up within minutes while temperature, pressure and speed stay normal. The usual cause is {info.imbalance_cause}. "
              f"Inspect the rotating element before restarting. Corrective action: clean and rebalance using procedure MP-02. Fault code {code}-VIB-02."),
        ("h2", f"5.3 {FAULT_TITLES['overheating']}"),
        ("p", f"Casing temperature ramps up over several hours while vibration stays in zone A or B. The usual cause is {info.cooling}. "
              f"Check coolant or air flow and ambient temperature first. Corrective action: restore cooling using procedure MP-03. Fault code {code}-TMP-03."),
        ("h2", f"5.4 {FAULT_TITLES['pressure_leak']}"),
        ("p", f"Discharge pressure falls away over one to two hours at normal speed and vibration. The usual cause is a leaking {info.pressure_part}. "
              f"Look for visible leakage and check isolation valves. Corrective action: replace the {info.pressure_part} using procedure MP-04. Fault code {code}-PRS-04."),
        ("h2", f"5.5 {FAULT_TITLES['speed_drop']}"),
        ("p", f"Shaft speed and load both fall while temperature is steady. The usual cause is {info.drive}. "
              f"Corrective action: inspect and restore the drive using procedure MP-05. Fault code {code}-SPD-05."),
        ("h2", "6. Maintenance procedures"),
        ("h2", "MP-01 Bearing replacement"),
        ("p", f"Estimated duration {info.bearing_hours:.0f} hours with two technicians. Required part: {info.bearing_part}; consumable: EP2 bearing grease (GRS-EP2)."),
        ("ol", ["Isolate and lock out the machine following site procedure SP-01. Verify zero energy.",
                "Allow the casing to cool below 40 °C. Relieve any trapped pressure following SP-03.",
                "Remove guards and the coupling or belt. Mark the alignment positions.",
                "Open the bearing housing, support the shaft and withdraw the bearing with a puller. Never hammer on the outer race.",
                "Inspect the shaft journal and housing bore for scoring. Record the findings.",
                f"Heat the new {info.bearing_part} bearing to 80 to 100 °C with an induction heater and slide it on to the shoulder.",
                "Pack with GRS-EP2 grease to one third of the free volume. Refit the housing and torque fasteners to the drawing values.",
                "Realign to within 0.05 mm, refit guards, remove locks and run for 30 minutes.",
                f"Acceptance: vibration back in zone A or B (below {v.mean * 1.8:.1f} mm/s) and temperature stable."]),
        ("h2", "MP-02 Cleaning and dynamic balancing"),
        ("p", "Estimated duration 3 hours. No spare parts unless damage is found."),
        ("ol", ["Isolate and lock out following SP-01.", "Clean deposits from the rotating element and inspect for missing or damaged parts.",
                "Fit trial weights and balance to grade G2.5 using a two-plane balancer.",
                f"Acceptance: vibration below {v.mean * 1.3:.1f} mm/s at rated speed."]),
        ("h2", "MP-03 Restoring cooling"),
        ("p", "Estimated duration 2 hours."),
        ("ol", ["Isolate and lock out following SP-01. Beware of hot surfaces.", f"Inspect for {info.cooling}.",
                "Clean cooling passages, fins or filters and replace failed cooling components.",
                f"Acceptance: casing temperature within {2 * t.noise:.1f} °C of the expected value after one hour at load."]),
        ("h2", f"MP-04 Replacing the {info.pressure_part}"),
        ("p", f"Estimated duration 4 hours. Required part: {info.pressure_part_no}."),
        ("ol", ["Isolate, lock out and depressurise following SP-01 and SP-03.", f"Dismantle to reach the {info.pressure_part} and remove it.",
                "Clean and inspect the sealing faces; replace if scored.", f"Fit the new {info.pressure_part} and reassemble.",
                f"Acceptance: discharge pressure back above {_limit(p, -RULE_SIGMA)} bar with no visible leakage."]),
        ("h2", "MP-05 Drive inspection"),
        ("p", "Estimated duration 2 hours."),
        ("ol", ["Isolate and lock out following SP-01.", f"Inspect for {info.drive}.", "Replace worn drive components and reset tension or alignment.",
                f"Acceptance: shaft speed back above {_limit(s, -RULE_SIGMA)} rpm at rated load."]),
        ("h2", "7. Safety precautions"),
        ("ul", ["Lock out and tag out every energy source before opening the machine (SP-01).",
                f"Surfaces can exceed {t.mean:.0f} °C in normal operation. Wear thermal gloves until the casing is below 40 °C.",
                f"The casing holds up to {p.mean:.1f} bar. Depressurise and verify before loosening any joint (SP-03).",
                "Never run with guards removed (SP-04)."]),
        ("h2", "8. Preventive maintenance schedule"),
        ("table", [["Interval", "Task"],
                   ["Weekly", "Visual inspection, leak check, listen for abnormal noise"],
                   ["Monthly", "Vibration and temperature route reading; compare with section 3"],
                   [f"Every {info.pm_days} days", "Lubrication, alignment check, fastener torque check"],
                   ["Yearly", "Open inspection, clearance measurement, protection test"]]),
    ]
    ext = info.fmt
    return CorpusDocument(
        filename=f"{etype.value}_manual.{ext}", title=f"{info.maker} {info.series} manual", doc_type="manual", version="Rev C, 2025",
        blocks=blocks, equipment_type=etype.value, equipment_model=info.models,
    )


def _fault_codes() -> CorpusDocument:
    rows = [["Code", "Equipment", "Symptom", "Likely component", "Procedure"]]
    for etype, info in TYPES.items():
        code, label = etype.name[0], PROFILES[etype].label
        rows += [
            [f"{code}-BRG-01", label, FAULT_TITLES["bearing_wear"], "Bearing", "MP-01"],
            [f"{code}-VIB-02", label, FAULT_TITLES["imbalance"], "Rotating element", "MP-02"],
            [f"{code}-TMP-03", label, FAULT_TITLES["overheating"], "Cooling path", "MP-03"],
            [f"{code}-PRS-04", label, FAULT_TITLES["pressure_leak"], info.pressure_part.capitalize(), "MP-04"],
            [f"{code}-SPD-05", label, FAULT_TITLES["speed_drop"], "Drive", "MP-05"],
        ]
    return CorpusDocument(
        "fault_code_reference.md", "Fault code reference", "fault_codes", "Rev 4, 2025",
        [("h1", "Fault code reference"), ("p", DISCLAIMER),
         ("h2", "How to read a code"),
         ("p", "A code has three parts: equipment letter (P pump, M motor, C compressor, F fan, G generator, B bearing assembly), "
               "fault family (BRG, VIB, TMP, PRS, SPD) and a two-digit number. The procedure column names the maintenance procedure "
               "in the equipment manual."),
         ("h2", "Code table"), ("table", rows),
         ("h2", "Severity guidance"),
         ("p", "BRG codes progress to failure if ignored: plan the repair before the predicted remaining life runs out. VIB codes are sudden; "
               "inspect before the next start. TMP, PRS and SPD codes usually leave time to schedule work in the next maintenance window.")],
    )


def _safety() -> CorpusDocument:
    return CorpusDocument(
        "site_safety_procedures.txt", "Site safety procedures", "safety", "Issue 7, 2025",
        [("h1", "Site safety procedures"), ("p", DISCLAIMER),
         ("h2", "SP-01 Lockout and tagout"),
         ("ol", ["Notify the control room and the area supervisor.", "Stop the machine using the normal stop sequence.",
                 "Open and lock the electrical isolator; each person working applies a personal lock and tag.",
                 "Isolate process, hydraulic and pneumatic energy and lock the valves.",
                 "Try to start the machine from the local station to prove isolation, then return the control to off.",
                 "Only the person who applied a lock may remove it."]),
         ("h2", "SP-02 Hot work"),
         ("p", "Welding, cutting and grinding need a hot work permit, a fire watch for 60 minutes after the work and removal of combustibles within 10 metres."),
         ("h2", "SP-03 Pressure isolation and release"),
         ("ol", ["Close and lock upstream and downstream isolation valves.", "Open the vent or drain slowly and wait for the gauge to read zero.",
                 "Leave the vent open while the joint is broken.", "Loosen the bolts furthest from you first."]),
         ("h2", "SP-04 Rotating equipment guarding"),
         ("p", "Guards must be in place before any test run. A test run with guards removed needs a written risk assessment signed by the maintenance engineer."),
         ("h2", "SP-05 Authorisation of work"),
         ("p", "Maintenance work orders must be approved by an authorised maintenance engineer before work starts. Work orders drafted by "
               "software are proposals only and carry no authority until approved.")],
    )


def _guideline() -> CorpusDocument:
    return CorpusDocument(
        "condition_monitoring_guideline.md", "Condition monitoring guideline", "guideline", "Version 2.1, 2025",
        [("h1", "Condition monitoring guideline"), ("p", DISCLAIMER),
         ("h2", "Reading sensor deviations"),
         ("p", "Compare every reading with the value expected at the current load. Express the difference in standard deviations of normal "
               f"operation. A deviation beyond {RULE_SIGMA:.0f} standard deviations for three consecutive readings is abnormal."),
         ("h2", "Telling fault modes apart"),
         ("table", [["Pattern", "Vibration", "Temperature", "Pressure", "Speed", "Most likely fault"],
                    ["Gradual, hours", "Rising and erratic", "Rising", "Slightly low", "Normal", "Bearing wear"],
                    ["Sudden, minutes", "Step up", "Normal", "Normal", "Normal", "Imbalance"],
                    ["Gradual, hours", "Normal", "Rising", "Normal", "Normal", "Cooling problem"],
                    ["Gradual, one to two hours", "Normal", "Normal", "Falling", "Normal", "Leak"],
                    ["Within an hour", "Normal", "Normal", "Normal", "Falling with load", "Drive problem"]]),
         ("h2", "Escalation"),
         ("p", "Escalate to the maintenance engineer when vibration reaches zone C, when predicted remaining life falls below 24 hours, or when two "
               "sensors are abnormal at once. Stop the machine at zone D or at any trip limit."),
         ("h2", "Using predictions"),
         ("p", "A remaining-life prediction is an estimate. Check it against the sensor trend and the last maintenance date before planning work, "
               "and record the outcome after the repair so the estimate can be judged.")],
    )


def build_documents() -> list[CorpusDocument]:
    return [*(_manual(etype) for etype in TYPES), _fault_codes(), _safety(), _guideline()]


# ---------- renderers ----------

def to_markdown(doc: CorpusDocument) -> str:
    out: list[str] = []
    for kind, content in doc.blocks:
        if kind == "h1":
            out.append(f"# {content}")
        elif kind == "h2":
            out.append(f"## {content}")
        elif kind == "p":
            out.append(str(content))
        elif kind in ("ul", "ol"):
            out.append("\n".join(f"{i}. {item}" if kind == "ol" else f"- {item}" for i, item in enumerate(content, 1)))  # type: ignore[arg-type]
        elif kind == "table":
            rows = content  # type: ignore[assignment]
            lines = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * len(rows[0])]  # type: ignore[index]
            lines += ["| " + " | ".join(row) + " |" for row in rows[1:]]  # type: ignore[index]
            out.append("\n".join(lines))
    return "\n\n".join(out) + "\n"


def to_text(doc: CorpusDocument) -> str:
    """Plain text with upper-case headings, as a legacy procedure file would look."""
    out: list[str] = []
    for kind, content in doc.blocks:
        if kind in ("h1", "h2"):
            out.append(str(content).upper())
        elif kind == "p":
            out.append(str(content))
        elif kind in ("ul", "ol"):
            out.append("\n".join(f"  {i}. {item}" for i, item in enumerate(content, 1)))  # type: ignore[arg-type]
    return "\n\n".join(out) + "\n"


def to_docx(doc: CorpusDocument, path: Path) -> None:
    import docx

    document = docx.Document()
    for kind, content in doc.blocks:
        if kind == "h1":
            document.add_heading(str(content), level=1)
        elif kind == "h2":
            document.add_heading(str(content), level=2)
        elif kind == "p":
            document.add_paragraph(str(content))
        elif kind in ("ul", "ol"):
            for item in content:  # type: ignore[union-attr]
                document.add_paragraph(str(item), style="List Number" if kind == "ol" else "List Bullet")
        elif kind == "table":
            rows = content  # type: ignore[assignment]
            table = document.add_table(rows=len(rows), cols=len(rows[0]))  # type: ignore[arg-type,index]
            table.style = "Table Grid"
            for r, row in enumerate(rows):  # type: ignore[arg-type]
                for c, value in enumerate(row):
                    table.cell(r, c).text = value
    document.save(str(path))


def to_pdf(doc: CorpusDocument, path: Path) -> None:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    story: list = []
    for kind, content in doc.blocks:
        if kind == "h1":
            story.append(Paragraph(str(content), styles["Title"]))
        elif kind == "h2":
            story.append(Paragraph(str(content), styles["Heading2"]))
        elif kind == "p":
            story.append(Paragraph(str(content), styles["BodyText"]))
        elif kind in ("ul", "ol"):
            items = [ListItem(Paragraph(str(item), styles["BodyText"])) for item in content]  # type: ignore[union-attr]
            story.append(ListFlowable(items, bulletType="1" if kind == "ol" else "bullet"))
        elif kind == "table":
            table = Table(content, repeatRows=1)  # type: ignore[arg-type]
            table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 8),
                                       ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey)]))
            story.append(table)
        story.append(Spacer(1, 6))
    # invariant: no creation timestamp, so the same content always gives the same file hash.
    SimpleDocTemplate(str(path), pagesize=A4, title=doc.title, invariant=1).build(story)


def write_corpus(directory: Path = KNOWLEDGE_DIR) -> list[tuple[CorpusDocument, Path]]:
    directory.mkdir(parents=True, exist_ok=True)
    written = []
    for doc in build_documents():
        path = directory / doc.filename
        suffix = path.suffix
        if suffix == ".pdf":
            to_pdf(doc, path)
        elif suffix == ".docx":
            to_docx(doc, path)
        elif suffix == ".txt":
            path.write_text(to_text(doc), encoding="utf-8")
        else:
            path.write_text(to_markdown(doc), encoding="utf-8")
        written.append((doc, path))
    return written


if __name__ == "__main__":
    for document, file_path in write_corpus():
        print(f"{document.doc_type:<12} {file_path.name}")
