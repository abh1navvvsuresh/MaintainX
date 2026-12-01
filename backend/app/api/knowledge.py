"""Knowledge base: documents, upload, hybrid search and retrieval evaluation."""

import json
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import CurrentUser, DbSession, require_roles
from app.core.errors import NotFoundError
from app.core.security import Role
from app.models import AuditLog, Document, User
from app.rag.evaluate import RESULT_PATH
from app.rag.index import KnowledgeIndex, get_index
from app.services import knowledge as knowledge_service
from app.services.knowledge import MAX_UPLOAD_BYTES, InvalidUpload

router = APIRouter(prefix="/knowledge", tags=["knowledge"])

Index = Annotated[KnowledgeIndex, Depends(get_index)]
Editor = Annotated[User, Depends(require_roles(Role.ADMIN, Role.OPS_MANAGER, Role.ENGINEER))]


class DocumentOut(BaseModel):
    id: int
    title: str
    filename: str
    doc_type: str
    equipment_type: str | None
    equipment_model: str | None
    version: str | None
    page_count: int | None
    chunk_count: int | None
    status: str
    origin: str
    error: str | None
    created_at: datetime


class ChunkOut(BaseModel):
    id: int
    ordinal: int
    heading: str
    page: int | None
    component: str | None
    text: str


class DocumentDetail(DocumentOut):
    chunks: list[ChunkOut]


class SearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    equipment_type: str | None = None
    doc_type: str | None = None
    component: str | None = None
    top_k: int = Field(default=5, ge=1, le=20)
    mode: Literal["hybrid_rerank", "hybrid", "dense", "bm25"] = "hybrid_rerank"


def _out(document: Document) -> DocumentOut:
    return DocumentOut(**{field: getattr(document, field) for field in DocumentOut.model_fields})


def _owned(db, user: User, document_id: int) -> Document:  # type: ignore[no-untyped-def]
    document = db.get(Document, document_id)
    if document is None or document.organization_id != user.organization_id:
        raise NotFoundError("Document was not found")
    return document


@router.get("/status")
def index_status(_: CurrentUser, index: Index) -> dict[str, Any]:
    return index.status()


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(user: CurrentUser, db: DbSession) -> list[DocumentOut]:
    rows = db.scalars(
        select(Document).where(Document.organization_id == user.organization_id).order_by(Document.doc_type, Document.title)
    )
    return [_out(d) for d in rows]


@router.get("/documents/{document_id}", response_model=DocumentDetail)
def get_document(document_id: int, user: CurrentUser, db: DbSession) -> DocumentDetail:
    document = _owned(db, user, document_id)
    return DocumentDetail(
        **_out(document).model_dump(),
        chunks=[ChunkOut(id=c.id, ordinal=c.ordinal, heading=c.heading, page=c.page, component=c.component, text=c.text) for c in document.chunks],
    )


@router.post("/documents", response_model=DocumentOut, status_code=201)
async def upload_document(
    user: Editor,
    db: DbSession,
    index: Index,
    file: Annotated[UploadFile, File()],
    doc_type: Annotated[str, Form()],
    title: Annotated[str | None, Form(max_length=240)] = None,
    equipment_type: Annotated[str | None, Form(max_length=40)] = None,
    equipment_model: Annotated[str | None, Form(max_length=120)] = None,
    version: Annotated[str | None, Form(max_length=40)] = None,
) -> DocumentOut:
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise InvalidUpload("The file is larger than 10 MB")
    document = knowledge_service.ingest_upload(
        db, index, user.organization_id, user.id, file.filename or "document", content,
        doc_type=doc_type, title=(title or "").strip() or None, equipment_type=equipment_type or None,
        equipment_model=equipment_model or None, version=version or None,
    )
    db.add(AuditLog(organization_id=user.organization_id, user_id=user.id, action="knowledge.upload",
                    entity_type="document", entity_id=str(document.id), details={"filename": document.filename}))
    return _out(document)


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(document_id: int, user: Editor, db: DbSession, index: Index) -> None:
    document = _owned(db, user, document_id)
    db.add(AuditLog(organization_id=user.organization_id, user_id=user.id, action="knowledge.delete",
                    entity_type="document", entity_id=str(document.id), details={"filename": document.filename}))
    knowledge_service.delete_document(db, index, user.organization_id, document_id)


@router.post("/demo-corpus")
def load_demo_corpus(db: DbSession, index: Index, user: Editor) -> dict[str, int]:
    """Generate and index the demonstration manuals and the repair records."""
    result = knowledge_service.load_demo_corpus(db, index, user.organization_id, user.id)
    db.add(AuditLog(organization_id=user.organization_id, user_id=user.id, action="knowledge.demo_corpus", details=result))
    return result


@router.post("/search")
def search(body: SearchRequest, _: CurrentUser, index: Index) -> dict[str, Any]:
    status = index.status()
    # Never claim a mode that did not run: report the one actually used.
    mode = body.mode
    if not status["dense_available"]:
        mode = "bm25"
    elif mode == "hybrid_rerank" and not status["reranker_available"]:
        mode = "hybrid"
    hits = index.search(
        body.query, equipment_type=body.equipment_type, doc_type=body.doc_type, component=body.component,
        top_k=body.top_k, mode=mode,
    )
    return {"query": body.query, "requested_mode": body.mode, "mode": mode, "results": [hit.as_dict() for hit in hits]}


@router.get("/evaluation")
def evaluation(_: CurrentUser) -> dict[str, Any] | None:
    """Latest saved retrieval evaluation, or null if it has not been run."""
    return json.loads(RESULT_PATH.read_text(encoding="utf-8")) if RESULT_PATH.exists() else None


@router.post("/evaluation")
def run_evaluation(_: Editor, index: Index) -> dict[str, Any]:
    from app.rag.evaluate import run_and_save

    return run_and_save(index)
