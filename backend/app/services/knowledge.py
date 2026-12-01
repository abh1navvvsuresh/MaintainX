"""Knowledge-base ingestion: validate, parse, chunk, store and index documents."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import BACKEND_DIR
from app.core.errors import AppError, ConflictError, NotFoundError
from app.models import Document, DocumentChunk, Machine, MaintenanceRecord
from app.rag.chunking import chunk_document
from app.rag.index import KnowledgeIndex
from app.rag.loaders import SUPPORTED_EXTENSIONS, UnsupportedDocument, load_document
from app.services.machines import equipment_label

CORPUS_DIR = BACKEND_DIR / "knowledge"
UPLOAD_DIR = BACKEND_DIR / "knowledge" / "uploads"
RECORDS_DIR = BACKEND_DIR / "knowledge" / "repair_records"
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
DOC_TYPES = ("manual", "specification", "fault_codes", "safety", "guideline", "repair_record")
_MAGIC = {".pdf": b"%PDF-", ".docx": b"PK\x03\x04"}


class InvalidUpload(AppError):
    status_code = 422
    code = "invalid_upload"


def validate_upload(filename: str, content: bytes) -> str:
    """Return the safe extension, or raise. Checks type, size and file signature; text
    formats must decode as UTF-8 so a renamed binary is rejected."""
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise InvalidUpload(f"Unsupported file type '{suffix or 'none'}'. Allowed: PDF, DOCX, MD, TXT.")
    if not content:
        raise InvalidUpload("The file is empty")
    if len(content) > MAX_UPLOAD_BYTES:
        raise InvalidUpload("The file is larger than 10 MB")
    if suffix in _MAGIC and not content.startswith(_MAGIC[suffix]):
        raise InvalidUpload(f"The file content is not a valid {suffix[1:].upper()} document")
    if suffix in (".md", ".txt"):
        try:
            content.decode("utf-8")
        except UnicodeDecodeError as error:
            raise InvalidUpload("Text files must be UTF-8") from error
        if b"\x00" in content:
            raise InvalidUpload("The file contains binary data")
    return suffix


def safe_filename(filename: str) -> str:
    """Strip any path and unusual characters from a client-supplied name."""
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename.replace("\\", "/")).name).strip("._")
    return name[:120] or "document"


def ingest_path(
    db: Session, index: KnowledgeIndex, organization_id: int, path: Path, *, doc_type: str, origin: str,
    title: str | None = None, equipment_type: str | None = None, equipment_model: str | None = None,
    version: str | None = None, user_id: int | None = None, filename: str | None = None,
) -> Document:
    content_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    duplicate = db.scalar(select(Document).where(Document.organization_id == organization_id, Document.content_hash == content_hash))
    if duplicate:
        raise ConflictError(f"This file is already in the knowledge base as '{duplicate.title}'")
    try:
        loaded = load_document(path)
    except UnsupportedDocument as error:
        raise InvalidUpload(str(error)) from error
    chunks = chunk_document(loaded)
    if not chunks:
        raise InvalidUpload("No indexable text was found in the document")

    document = Document(
        organization_id=organization_id, title=title or loaded.title, filename=filename or path.name, doc_type=doc_type,
        equipment_type=equipment_type, equipment_model=equipment_model, version=version, content_hash=content_hash,
        page_count=loaded.page_count, chunk_count=len(chunks), status="indexed", uploaded_by_user_id=user_id, origin=origin,
    )
    document.chunks = [
        DocumentChunk(ordinal=c.ordinal, heading=c.heading[:300], page=c.page, component=c.component, text=c.text) for c in chunks
    ]
    db.add(document)
    db.flush()
    try:
        index.add(document, document.chunks)
    except Exception as error:  # noqa: BLE001 - keep the document, record why indexing failed
        document.status, document.error = "failed", str(error)[:500]
    return document


def ingest_upload(db: Session, index: KnowledgeIndex, organization_id: int, user_id: int, filename: str, content: bytes, **meta) -> Document:  # type: ignore[no-untyped-def]
    suffix = validate_upload(filename, content)
    if meta.get("doc_type") not in DOC_TYPES:
        raise InvalidUpload(f"Unknown document type '{meta.get('doc_type')}'")
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    # Stored under its content hash: the client's file name never becomes a path.
    stored = UPLOAD_DIR / f"{hashlib.sha256(content).hexdigest()[:32]}{suffix}"
    stored.write_bytes(content)
    try:
        return ingest_path(db, index, organization_id, stored, origin="upload", user_id=user_id, filename=safe_filename(filename), **meta)
    except Exception:
        stored.unlink(missing_ok=True)
        raise


def delete_document(db: Session, index: KnowledgeIndex, organization_id: int, document_id: int) -> None:
    document = db.get(Document, document_id)
    if document is None or document.organization_id != organization_id:
        raise NotFoundError("Document was not found")
    index.remove(document.id)
    db.delete(document)


def write_repair_records(db: Session, organization_id: int) -> list[tuple[Machine, Path]]:
    """One Markdown file per machine from its maintenance history, so past repairs are
    retrievable as "similar incidents". The history itself is simulated seed data."""
    RECORDS_DIR.mkdir(parents=True, exist_ok=True)
    written = []
    machines = db.scalars(select(Machine).where(Machine.organization_id == organization_id).order_by(Machine.code)).all()
    for machine in machines:
        records = db.scalars(
            select(MaintenanceRecord).where(MaintenanceRecord.machine_id == machine.id).order_by(MaintenanceRecord.performed_at.desc())
        ).all()
        if not records:
            continue
        lines = [
            f"# Repair history: {machine.code} {machine.name}",
            "",
            f"Simulated maintenance records for {machine.code} ({equipment_label(machine.equipment_type)}, "
            f"{machine.manufacturer} {machine.model}, {machine.location}). Generated from the maintenance history table.",
        ]
        for record in records:
            lines += [
                "",
                f"## {record.performed_at:%Y-%m-%d} {record.kind} maintenance on {machine.code}",
                "",
                f"{record.summary}. Machine: {machine.code} {machine.name}. Type of work: {record.kind}."
                + (f" Component: {record.component_category.replace('_', ' ')}." if record.component_category else "")
                + (f" Replaced: {', '.join(c.replace('_', ' ') for c in record.replaced_components)}." if record.replaced_components else "")
                + (f" Downtime: {record.downtime_hours} hours." if record.downtime_hours is not None else "")
                + (f" Outcome: {record.outcome}." if record.outcome else "")
                + (f" Technician observations: {record.observations.strip()}" if record.observations else ""),
            ]
        path = RECORDS_DIR / f"repair_history_{machine.code}.md"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        written.append((machine, path))
    return written


def load_demo_corpus(db: Session, index: KnowledgeIndex, organization_id: int, user_id: int | None = None) -> dict[str, int]:
    """Generate and ingest the demonstration manuals plus repair records. Idempotent:
    generated files that are already loaded are skipped."""
    from app.rag.corpus import write_corpus

    added = skipped = 0
    jobs: list[tuple[Path, dict]] = [
        (path, dict(doc_type=doc.doc_type, origin="demo_corpus", title=doc.title, equipment_type=doc.equipment_type,
                    equipment_model=doc.equipment_model, version=doc.version))
        for doc, path in write_corpus(CORPUS_DIR)
    ]
    jobs += [
        (path, dict(doc_type="repair_record", origin="maintenance_records", equipment_type=machine.equipment_type,
                    equipment_model=machine.model))
        for machine, path in write_repair_records(db, organization_id)
    ]
    # Generated binaries (DOCX, PDF) are not byte-stable between runs, so "already loaded"
    # is decided by file name for generated documents rather than by content hash.
    existing = set(db.scalars(
        select(Document.filename).where(Document.organization_id == organization_id, Document.origin != "upload")
    ))
    for path, meta in jobs:
        if path.name in existing:
            skipped += 1
            continue
        try:
            ingest_path(db, index, organization_id, path, user_id=user_id, **meta)
            added += 1
        except ConflictError:
            skipped += 1
    return {"added": added, "skipped": skipped}
