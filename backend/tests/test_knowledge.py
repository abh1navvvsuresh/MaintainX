"""Knowledge base: loaders, chunking, upload validation, keyword retrieval and the API.

These tests use the keyword (BM25) leg only, so they need no model downloads. Dense
retrieval and reranking are measured separately by `python -m app.rag.evaluate`.
"""

import pytest
from sqlalchemy import select

from app.main import app
from app.models import AuditLog, Document, DocumentChunk
from app.rag.chunking import MAX_SECTION_CHARS, chunk_document, infer_component
from app.rag.index import KnowledgeIndex, get_index, tokenize
from app.rag.loaders import LoadedDocument, Section, UnsupportedDocument, load_document
from app.services import knowledge as knowledge_service
from app.services.knowledge import InvalidUpload, safe_filename, validate_upload
from tests.conftest import login

API = "/api/v1"

pytest.importorskip("rank_bm25", reason="install requirements-rag.txt to run knowledge tests")

MANUAL = """# Test Pump Manual

Intro paragraph about the pump.

## 1. Specifications

| Parameter | Nominal | Unit |
|---|---|---|
| Vibration velocity | 2.4 | mm/s |

## MP-01 Bearing replacement

1. Lock out the machine following SP-01.
2. Withdraw the bearing with a puller.
3. Fit the new BRG-6312 bearing and pack with grease.
"""


class KeywordOnlyIndex(KnowledgeIndex):
    """Index with the embedding stack switched off, as on a machine without the models."""

    def _dense(self):
        self._dense_error = "disabled in tests"
        return None

    def _cross_encoder(self):
        self._rerank_error = "disabled in tests"
        return None


@pytest.fixture()
def index(session_factory, db, tmp_path, monkeypatch):
    monkeypatch.setattr(knowledge_service, "CORPUS_DIR", tmp_path / "corpus")
    monkeypatch.setattr(knowledge_service, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(knowledge_service, "RECORDS_DIR", tmp_path / "records")
    idx = KeywordOnlyIndex(session_factory, ":memory:")
    app.dependency_overrides[get_index] = lambda: idx
    yield idx
    for document in db.scalars(select(Document)).all():
        db.delete(document)
    db.commit()


# ---------- loaders ----------

def test_markdown_loader_splits_by_heading_and_keeps_tables(tmp_path):
    path = tmp_path / "manual.md"
    path.write_text(MANUAL, encoding="utf-8")
    loaded = load_document(path)
    assert loaded.title == "Test Pump Manual"
    assert [s.heading for s in loaded.sections] == ["Introduction", "1. Specifications", "MP-01 Bearing replacement"]
    assert "| Vibration velocity | 2.4 | mm/s |" in loaded.sections[1].text
    assert loaded.sections[2].text.count("\n") == 2  # the three steps stay together


def test_text_loader_treats_capital_lines_as_headings(tmp_path):
    path = tmp_path / "safety.txt"
    path.write_text("SITE SAFETY PROCEDURES\n\nGeneral note.\n\nSP-01 LOCKOUT AND TAGOUT\n\n  1. Notify the control room.\n  2. Apply your lock.\n", encoding="utf-8")
    loaded = load_document(path)
    assert loaded.title == "Site safety procedures"
    assert [s.heading for s in loaded.sections] == ["Introduction", "SP-01 LOCKOUT AND TAGOUT"]
    assert "Apply your lock" in loaded.sections[1].text


def test_docx_and_pdf_loaders_recover_headings_tables_and_pages(tmp_path):
    pytest.importorskip("docx")
    pytest.importorskip("pdfplumber")
    pytest.importorskip("reportlab")
    from app.rag.corpus import build_documents, to_docx, to_pdf

    manual = next(d for d in build_documents() if d.filename == "pump_manual.pdf")
    for suffix, render in ((".docx", to_docx), (".pdf", to_pdf)):
        path = tmp_path / f"manual{suffix}"
        render(manual, path)
        loaded = load_document(path)
        headings = [s.heading for s in loaded.sections]
        assert "Halvorsen Flow" in loaded.title, suffix
        assert any(h.startswith("MP-01") for h in headings) and any("Alarm and trip limits" in h for h in headings), (suffix, headings)
        limits = next(s for s in loaded.sections if "Alarm and trip limits" in s.heading)
        assert "| Parameter | Alert limit | Trip limit | Unit |" in limits.text, suffix  # table kept as a table
        steps = next(s for s in loaded.sections if s.heading.startswith("MP-01"))
        assert "induction heater" in steps.text
        if suffix == ".pdf":
            assert loaded.page_count and loaded.page_count >= 2 and steps.page is not None


def test_unsupported_and_empty_documents_are_rejected(tmp_path):
    exe = tmp_path / "tool.exe"
    exe.write_bytes(b"MZ")
    with pytest.raises(UnsupportedDocument):
        load_document(exe)
    empty = tmp_path / "empty.md"
    empty.write_text("\n\n", encoding="utf-8")
    with pytest.raises(UnsupportedDocument):
        load_document(empty)


# ---------- chunking ----------

def test_chunks_never_cross_sections_and_long_sections_are_split():
    long_text = " ".join(f"Sentence number {i} about cooling water flow." for i in range(120))
    document = LoadedDocument("Doc", [Section("Short", "A short section about the bearing housing and grease."), Section("Long", long_text, page=3)])
    chunks = chunk_document(document)
    assert chunks[0].heading == "Short" and len([c for c in chunks if c.heading == "Short"]) == 1
    long_chunks = [c for c in chunks if c.heading == "Long"]
    assert len(long_chunks) > 1 and all(len(c.text) <= MAX_SECTION_CHARS and c.page == 3 for c in long_chunks)
    assert [c.ordinal for c in chunks] == list(range(len(chunks)))
    assert "Doc | Short" in chunks[0].embedding_text("Doc")


def test_component_inference():
    assert infer_component("MP-01 Bearing replacement", "Pack with grease.") == "bearing"
    assert infer_component("MP-04", "Replace the mechanical seal and check for a leak.") == "seal"
    assert infer_component("Scope", "This manual covers two models.") is None


def test_tokenizer_keeps_codes_whole_and_in_parts():
    tokens = tokenize("See MP-01 and fault P-BRG-01.")
    assert {"mp-01", "mp", "01", "p-brg-01", "brg"} <= set(tokens)


# ---------- upload validation ----------

def test_upload_validation_checks_type_size_and_signature():
    assert validate_upload("manual.PDF", b"%PDF-1.7 ...") == ".pdf"
    assert validate_upload("notes.md", b"# Notes\n") == ".md"
    for name, content, reason in [
        ("run.exe", b"MZ", "Unsupported"),
        ("manual.pdf", b"<html>not a pdf</html>", "not a valid PDF"),
        ("manual.docx", b"plain text", "not a valid DOCX"),
        ("notes.txt", b"\xff\xfe\x00binary", "UTF-8"),
        ("notes.md", b"", "empty"),
        ("big.txt", b"a" * (10 * 1024 * 1024 + 1), "larger than"),
    ]:
        with pytest.raises(InvalidUpload, match=reason):
            validate_upload(name, content)


def test_client_filenames_cannot_carry_paths():
    assert safe_filename("..\\..\\windows\\system32\\evil.md") == "evil.md"
    assert safe_filename("../../etc/passwd") == "passwd"
    assert safe_filename("my manual (v2).pdf") == "my_manual_v2_.pdf"
    assert safe_filename("...") == "document"


# ---------- API ----------

def _upload(client, headers, name="manual.md", content=MANUAL.encode(), **fields):
    data = {"doc_type": "manual", "equipment_type": "pump", **fields}
    return client.post(f"{API}/knowledge/documents", headers=headers, files={"file": (name, content)}, data=data)


def test_upload_requires_an_editing_role(client, index):
    assert _upload(client, {}).status_code == 401
    assert _upload(client, login(client, "viewer@meridian.example")).status_code == 403
    assert _upload(client, login(client, "technician@meridian.example")).status_code == 403


def test_upload_indexes_the_document_and_rejects_duplicates_and_bad_files(client, index, db):
    engineer = login(client, "engineer@meridian.example")
    created = _upload(client, engineer, name="..\\..\\pump manual.md", version="Rev A")
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["title"] == "Test Pump Manual" and body["filename"] == "pump_manual.md"
    assert body["status"] == "indexed" and body["origin"] == "upload" and body["chunk_count"] == 3

    assert _upload(client, engineer).status_code == 409  # same content
    assert _upload(client, engineer, name="x.pdf", content=b"not a pdf").status_code == 422
    assert _upload(client, engineer, content=b"# Other\n\n## A\n\nSome different text here.", doc_type="novel").status_code == 422

    detail = client.get(f"{API}/knowledge/documents/{body['id']}", headers=engineer).json()
    assert [c["heading"] for c in detail["chunks"]] == ["Introduction", "1. Specifications", "MP-01 Bearing replacement"]
    assert detail["chunks"][2]["component"] == "bearing"
    assert db.scalar(select(AuditLog).where(AuditLog.action == "knowledge.upload")) is not None


def test_search_returns_cited_chunks_and_reports_the_mode_that_ran(client, index):
    engineer = login(client, "engineer@meridian.example")
    document_id = _upload(client, engineer).json()["id"]
    status = client.get(f"{API}/knowledge/status", headers=engineer).json()
    assert status["effective_mode"] == "bm25" and status["chunks_indexed"] == 3 and status["dense_available"] is False

    response = client.post(f"{API}/knowledge/search", headers=engineer, json={"query": "how to replace the bearing BRG-6312"}).json()
    assert response["requested_mode"] == "hybrid_rerank" and response["mode"] == "bm25"  # honest about the fallback
    top = response["results"][0]
    assert top["heading"] == "MP-01 Bearing replacement" and top["document_id"] == document_id
    assert top["citation"] == "Test Pump Manual, § MP-01 Bearing replacement"
    assert top["scores"]["bm25_rank"] == 1 and top["scores"]["dense"] is None and top["scores"]["rerank"] is None

    assert client.post(f"{API}/knowledge/search", headers=engineer, json={"query": "bearing", "equipment_type": "compressor"}).json()["results"] == []
    assert client.post(f"{API}/knowledge/search", headers=engineer, json={"query": "bearing", "component": "seal"}).json()["results"] == []
    assert client.post(f"{API}/knowledge/search", headers=engineer, json={"query": "zzzqqq nothing matches"}).json()["results"] == []
    assert client.post(f"{API}/knowledge/search", headers=engineer, json={"query": "x"}).status_code == 422


def test_delete_removes_the_document_from_search(client, index, db):
    engineer = login(client, "engineer@meridian.example")
    document_id = _upload(client, engineer).json()["id"]
    assert client.delete(f"{API}/knowledge/documents/{document_id}", headers=login(client, "viewer@meridian.example")).status_code == 403
    assert client.delete(f"{API}/knowledge/documents/{document_id}", headers=engineer).status_code == 204
    assert db.scalar(select(DocumentChunk).where(DocumentChunk.document_id == document_id)) is None
    assert client.post(f"{API}/knowledge/search", headers=engineer, json={"query": "bearing replacement"}).json()["results"] == []
    assert client.get(f"{API}/knowledge/documents/{document_id}", headers=engineer).status_code == 404


def test_demo_corpus_loads_once_and_answers_cross_document_questions(client, index):
    pytest.importorskip("docx")
    pytest.importorskip("pdfplumber")
    pytest.importorskip("reportlab")
    engineer = login(client, "engineer@meridian.example")
    first = client.post(f"{API}/knowledge/demo-corpus", headers=engineer).json()
    assert first["added"] >= 9 + 18 and first["skipped"] == 0  # manuals and references, plus one history per machine
    assert client.post(f"{API}/knowledge/demo-corpus", headers=engineer).json()["added"] == 0  # idempotent

    documents = client.get(f"{API}/knowledge/documents", headers=engineer).json()
    assert {d["origin"] for d in documents} == {"demo_corpus", "maintenance_records"}
    assert {"manual", "fault_codes", "safety", "guideline", "repair_record"} == {d["doc_type"] for d in documents}

    def top(query, **filters):
        results = client.post(f"{API}/knowledge/search", headers=engineer, json={"query": query, **filters}).json()["results"]
        return results[0] if results else None

    assert top("SP-01")["filename"] == "site_safety_procedures.txt"
    assert "C-PRS-04" in top("C-PRS-04")["text"]
    assert top("replace mechanical seal SEAL-MS45")["filename"] == "pump_manual.pdf"
    scoped = top("bearing replacement procedure", equipment_type="compressor", doc_type="manual")
    assert scoped["filename"] == "compressor_manual.md" and scoped["heading"].startswith("MP-01")
    history = top("repair history P-104", doc_type="repair_record")
    assert history["filename"] == "repair_history_P-104.md"
