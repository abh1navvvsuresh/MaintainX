"""Retrieval evaluation.

    python -m app.rag.evaluate      # run with the API stopped (embedded Qdrant is single-process)

A fixed question set, each with the section that answers it, is run through every
retrieval mode. A hit is a retrieved chunk from the expected file whose heading contains
the expected text. Metrics: hit rate at 1, 3 and 5, and mean reciprocal rank over the top
5. Results are written to data/rag_evaluation.json and shown on the Knowledge Base page.

Limits worth knowing: the questions were written by the same author as the corpus, the
corpus is small and synthetic, and this measures retrieval only, not generated answers.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from app.core.config import BACKEND_DIR
from app.rag.index import MODES, KnowledgeIndex

RESULT_PATH = BACKEND_DIR / "data" / "rag_evaluation.json"
TOP_K = 5

# (question, expected filename, expected heading text)
QUESTIONS: list[tuple[str, str, str]] = [
    # symptoms described in plain language (favours semantic search)
    ("The pump is shaking more and more and running hotter over the last few hours, what is wrong?", "pump_manual.pdf", "Rising vibration"),
    ("Compressor outlet pressure keeps dropping but it sounds normal", "compressor_manual.md", "Loss of discharge pressure"),
    ("Our induced draft fan suddenly started vibrating a lot, nothing else changed", "industrial_fan_manual.md", "Sudden step increase"),
    ("Why would an electric motor get hot when vibration looks fine?", "electric_motor_manual.docx", "Temperature climbing"),
    ("The generator is slowing down and producing less load", "generator_manual.md", "Loss of shaft speed"),
    ("Bearing set temperature and vibration are both creeping up", "bearing_assembly_manual.md", "Rising vibration"),
    ("How can I tell a cooling problem from bearing wear using the sensors?", "condition_monitoring_guideline.md", "Telling fault modes apart"),
    ("When should an operator call the maintenance engineer?", "condition_monitoring_guideline.md", "Escalation"),
    ("How much should I trust a remaining life prediction?", "condition_monitoring_guideline.md", "Using predictions"),
    ("What does it mean when a reading is several standard deviations from expected?", "condition_monitoring_guideline.md", "Reading sensor deviations"),
    # procedures
    ("How do I replace the bearing on the centrifugal pump?", "pump_manual.pdf", "MP-01"),
    ("Steps to change a motor bearing", "electric_motor_manual.docx", "MP-01"),
    ("How do I rebalance the fan after cleaning the blades?", "industrial_fan_manual.md", "MP-02"),
    ("Procedure for fixing compressor overheating", "compressor_manual.md", "MP-03"),
    ("How do I replace the mechanical seal on the pump?", "pump_manual.pdf", "MP-04"),
    ("Replacing the suction valve on the rotary compressor", "compressor_manual.md", "MP-04"),
    ("How do I check the fan belt drive when speed has dropped?", "industrial_fan_manual.md", "MP-05"),
    ("Generator cooling restoration steps", "generator_manual.md", "MP-03"),
    # limits and specifications (tables)
    ("What is the vibration alert limit for the pump?", "pump_manual.pdf", "Alarm and trip limits"),
    ("At what temperature should the compressor be tripped?", "compressor_manual.md", "Alarm and trip limits"),
    ("Nominal shaft speed of the VD-series motor", "electric_motor_manual.docx", "Technical specifications"),
    ("What vibration level is zone C for the industrial fan?", "industrial_fan_manual.md", "Vibration severity"),
    ("Rated discharge pressure of the generator set", "generator_manual.md", "Technical specifications"),
    ("How often should the bearing assembly be lubricated?", "bearing_assembly_manual.md", "Preventive maintenance"),
    ("Yearly maintenance tasks for the pump", "pump_manual.pdf", "Preventive maintenance"),
    # safety
    ("How do I lock out a machine before working on it?", "site_safety_procedures.txt", "SP-01"),
    ("What do I need before welding near the compressor?", "site_safety_procedures.txt", "SP-02"),
    ("How do I safely release trapped pressure before opening a joint?", "site_safety_procedures.txt", "SP-03"),
    ("Can I do a test run with the guards off?", "site_safety_procedures.txt", "SP-04"),
    ("Who has to approve a work order before work starts?", "site_safety_procedures.txt", "SP-05"),
    ("Is the pump casing hot to touch during operation?", "pump_manual.pdf", "Safety precautions"),
    # exact codes and part numbers (favours keyword search)
    ("P-BRG-01", "fault_code_reference.md", "Code table"),
    ("What does fault code C-PRS-04 mean?", "fault_code_reference.md", "Code table"),
    ("How do I read a fault code like F-VIB-02?", "fault_code_reference.md", "How to read a code"),
    ("Which fault codes are urgent?", "fault_code_reference.md", "Severity guidance"),
    ("SEAL-MS45", "pump_manual.pdf", "MP-04"),
    ("Where is VLV-BP55 used?", "compressor_manual.md", "MP-04"),
    ("GRS-EP2 grease quantity when fitting a pump bearing", "pump_manual.pdf", "MP-01"),
    ("SP-03", "site_safety_procedures.txt", "SP-03"),
    ("MP-02 acceptance criterion for the generator", "generator_manual.md", "MP-02"),
]


def evaluate(index: KnowledgeIndex) -> dict:
    status = index.status()
    modes = [m for m in MODES if (status["dense_available"] or m == "bm25") and (status["reranker_available"] or m != "hybrid_rerank")]
    results: dict[str, dict] = {}
    misses: dict[str, list[dict]] = {}
    for mode in modes:
        ranks: list[int | None] = []
        for question, filename, heading in QUESTIONS:
            hits = index.search(question, top_k=TOP_K, mode=mode)
            rank = next((i for i, hit in enumerate(hits, 1) if hit.filename == filename and heading.lower() in hit.heading.lower()), None)
            ranks.append(rank)
            if rank is None:
                misses.setdefault(mode, []).append({
                    "question": question, "expected": f"{filename} § {heading}",
                    "top_result": f"{hits[0].filename} § {hits[0].heading}" if hits else None,
                })
        n = len(ranks)
        results[mode] = {
            "hit_at_1": round(sum(r == 1 for r in ranks) / n, 3),
            "hit_at_3": round(sum(r is not None and r <= 3 for r in ranks) / n, 3),
            "hit_at_5": round(sum(r is not None for r in ranks) / n, 3),
            "mrr": round(sum(1 / r for r in ranks if r) / n, 3),
        }
    return {
        "evaluated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "questions": len(QUESTIONS),
        "top_k": TOP_K,
        "chunks_indexed": status["chunks_indexed"],
        "embedding_model": status["embedding_model"],
        "reranker_model": status["reranker_model"],
        "modes": results,
        "misses": misses,
        "caveat": "Small synthetic corpus; questions written by the corpus author; retrieval only, no generated answers.",
    }


def run_and_save(index: KnowledgeIndex) -> dict:
    report = evaluate(index)
    RESULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    from sqlalchemy import select

    from app.database.session import SessionLocal
    from app.models import Organization
    from app.rag.index import get_index
    from app.services.knowledge import load_demo_corpus

    index = get_index()
    with SessionLocal() as db:
        org_id = db.scalar(select(Organization.id).limit(1))
        print("corpus:", load_demo_corpus(db, index, org_id))
        db.commit()
    report = run_and_save(index)
    print(f"{report['questions']} questions over {report['chunks_indexed']} chunks")
    for mode, metrics in report["modes"].items():
        print(f"  {mode:<14} {metrics}")
    index.close()
