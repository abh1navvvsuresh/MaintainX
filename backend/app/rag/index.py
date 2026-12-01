"""Hybrid retrieval over the knowledge base.

Pipeline: dense search (Sentence Transformers embeddings in Qdrant, via LangChain) and
keyword search (BM25) run side by side, their rankings are fused with Reciprocal Rank
Fusion, and a cross-encoder reranks the fused candidates. Metadata filters apply to both
legs. Every hit carries the document, section and page it came from, so a citation is
always a pointer to stored text and never generated.

Retrieved text is DATA. Callers must never treat it as instructions.
"""

from __future__ import annotations

import logging
import math
import re
import threading
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import BACKEND_DIR
from app.models import Document, DocumentChunk

logger = logging.getLogger("maintainx.rag")

EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
COLLECTION = "knowledge"
EMBEDDING_SIZE = 384
CANDIDATES = 30  # per retrieval leg
# Fused candidates passed to the cross-encoder. Manuals share section names (every one has
# an MP-01), so a small pool lets look-alike sections crowd out the right one.
RERANK_POOL = 24
RRF_K = 60
ANY = "any"  # equipment_type stored for documents that apply to every machine
MODES = ("hybrid_rerank", "hybrid", "dense", "bm25")

_TOKEN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def tokenize(text: str) -> list[str]:
    """Lower-case word tokens. Hyphenated codes ("MP-01", "P-BRG-01") are kept whole and
    also split into parts, so both exact-code and partial queries match."""
    tokens: list[str] = []
    for token in _TOKEN.findall(text.lower()):
        tokens.append(token)
        if "-" in token:
            tokens.extend(token.split("-"))
    return tokens


@dataclass
class Hit:
    chunk_id: int
    document_id: int
    title: str
    filename: str
    doc_type: str
    equipment_type: str | None
    heading: str
    page: int | None
    component: str | None
    text: str
    scores: dict[str, float | int | None] = field(default_factory=dict)

    @property
    def citation(self) -> str:
        page = f", p. {self.page}" if self.page else ""
        return f"{self.title}, § {self.heading}{page}"

    def as_dict(self) -> dict:
        return asdict(self) | {"citation": self.citation}


class KnowledgeIndex:
    def __init__(self, session_factory: Callable[[], Session], qdrant_path: Path | str | None = None) -> None:
        self._session_factory = session_factory
        self._qdrant_path = qdrant_path if qdrant_path is not None else BACKEND_DIR / "qdrant_data"
        self._lock = threading.RLock()
        self._store = None
        self._client = None
        self._reranker = None
        self._dense_error: str | None = None
        self._rerank_error: str | None = None
        self._bm25 = None
        self._bm25_ids: list[int] = []
        self._bm25_dirty = True

    # ---------- lazy components ----------

    def _dense(self):  # type: ignore[no-untyped-def]
        """LangChain Qdrant vector store, or None when the embedding stack is unavailable."""
        with self._lock:
            if self._store is not None or self._dense_error:
                return self._store
            try:
                from langchain_huggingface import HuggingFaceEmbeddings
                from langchain_qdrant import QdrantVectorStore
                from qdrant_client import QdrantClient
                from qdrant_client.http import models

                embeddings = HuggingFaceEmbeddings(model_name=EMBEDDING_MODEL, encode_kwargs={"normalize_embeddings": True})
                self._client = QdrantClient(location=":memory:") if self._qdrant_path == ":memory:" else QdrantClient(path=str(self._qdrant_path))
                if not self._client.collection_exists(COLLECTION):
                    self._client.create_collection(
                        COLLECTION, vectors_config=models.VectorParams(size=EMBEDDING_SIZE, distance=models.Distance.COSINE)
                    )
                self._store = QdrantVectorStore(client=self._client, collection_name=COLLECTION, embedding=embeddings)
            except ImportError as error:
                self._dense_error = f"embedding libraries not installed ({error.name})"
            except Exception as error:  # noqa: BLE001
                self._dense_error = f"vector store unavailable: {error}"
                logger.warning("Dense retrieval disabled: %s", error)
            return self._store

    def _cross_encoder(self):  # type: ignore[no-untyped-def]
        with self._lock:
            if self._reranker is not None or self._rerank_error:
                return self._reranker
            try:
                from sentence_transformers import CrossEncoder

                self._reranker = CrossEncoder(RERANKER_MODEL)
            except ImportError as error:
                self._rerank_error = f"reranker library not installed ({error.name})"
            except Exception as error:  # noqa: BLE001
                self._rerank_error = f"reranker unavailable: {error}"
                logger.warning("Reranking disabled: %s", error)
            return self._reranker

    def _keyword(self):  # type: ignore[no-untyped-def]
        with self._lock:
            if self._bm25_dirty:
                from rank_bm25 import BM25Okapi

                with self._session_factory() as db:
                    rows = db.execute(
                        select(DocumentChunk.id, DocumentChunk.heading, DocumentChunk.text, Document.title)
                        .join(Document, Document.id == DocumentChunk.document_id)
                        .order_by(DocumentChunk.id)
                    ).all()
                self._bm25_ids = [row.id for row in rows]
                # The heading is counted three times: a section titled "SP-01 ..." should outrank
                # a section that merely refers to SP-01.
                self._bm25 = BM25Okapi([tokenize(f"{row.title} {(row.heading + ' ') * 3}{row.text}") for row in rows]) if rows else None
                self._bm25_dirty = False
            return self._bm25

    def status(self) -> dict:
        dense = self._dense() is not None
        reranker = self._cross_encoder() is not None
        with self._session_factory() as db:
            chunks = db.query(DocumentChunk).count()
        return {
            "dense_available": dense,
            "reranker_available": reranker,
            "embedding_model": EMBEDDING_MODEL if dense else None,
            "reranker_model": RERANKER_MODEL if reranker else None,
            "vector_store": "Qdrant (embedded)" if dense else None,
            "keyword_index": "BM25",
            "chunks_indexed": chunks,
            "degraded_reason": self._dense_error or self._rerank_error,
            "effective_mode": "hybrid_rerank" if dense and reranker else "hybrid" if dense else "bm25",
        }

    # ---------- writes ----------

    @staticmethod
    def _point_id(chunk_id: int) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"maintainx-chunk-{chunk_id}"))

    def add(self, document: Document, chunks: list[DocumentChunk]) -> None:
        """Index chunks that are already stored in the database."""
        with self._lock:
            self._bm25_dirty = True
            store = self._dense()
            if store is None or not chunks:
                return
            store.add_texts(
                texts=[f"{document.title} | {chunk.heading}\n{chunk.text}" for chunk in chunks],
                metadatas=[
                    {"chunk_id": chunk.id, "document_id": document.id, "doc_type": document.doc_type,
                     "equipment_type": document.equipment_type or ANY, "component": chunk.component or "none"}
                    for chunk in chunks
                ],
                ids=[self._point_id(chunk.id) for chunk in chunks],
            )

    def remove(self, document_id: int) -> None:
        with self._lock:
            self._bm25_dirty = True
            if self._dense() is None:
                return
            from qdrant_client.http import models

            self._client.delete(  # type: ignore[union-attr]
                COLLECTION,
                points_selector=models.FilterSelector(filter=models.Filter(must=[
                    models.FieldCondition(key="metadata.document_id", match=models.MatchValue(value=document_id))
                ])),
            )

    # ---------- search ----------

    def _dense_search(self, query: str, equipment_type: str | None, doc_type: str | None, component: str | None) -> list[tuple[int, float]]:
        store = self._dense()
        if store is None:
            return []
        from qdrant_client.http import models

        must = []
        if equipment_type:
            must.append(models.FieldCondition(key="metadata.equipment_type", match=models.MatchAny(any=[equipment_type, ANY])))
        if doc_type:
            must.append(models.FieldCondition(key="metadata.doc_type", match=models.MatchValue(value=doc_type)))
        if component:
            must.append(models.FieldCondition(key="metadata.component", match=models.MatchValue(value=component)))
        with self._lock:
            results = store.similarity_search_with_score(query, k=CANDIDATES, filter=models.Filter(must=must) if must else None)
        return [(int(doc.metadata["chunk_id"]), float(score)) for doc, score in results]

    def _keyword_search(self, query: str, allowed: set[int] | None) -> list[tuple[int, float]]:
        bm25 = self._keyword()
        if bm25 is None:
            return []
        scores = bm25.get_scores(tokenize(query))
        ranked = sorted(zip(self._bm25_ids, scores, strict=True), key=lambda pair: -pair[1])
        return [(cid, float(s)) for cid, s in ranked if s > 0 and (allowed is None or cid in allowed)][:CANDIDATES]

    def search(
        self, query: str, *, equipment_type: str | None = None, doc_type: str | None = None,
        component: str | None = None, top_k: int = 5, mode: str = "hybrid_rerank",
    ) -> list[Hit]:
        if mode not in MODES:
            raise ValueError(f"Unknown mode '{mode}'")
        query = query.strip()
        if not query:
            return []

        with self._session_factory() as db:
            allowed: set[int] | None = None
            if equipment_type or doc_type or component:
                stmt = select(DocumentChunk.id).join(Document, Document.id == DocumentChunk.document_id)
                if equipment_type:
                    stmt = stmt.where((Document.equipment_type == equipment_type) | (Document.equipment_type.is_(None)))
                if doc_type:
                    stmt = stmt.where(Document.doc_type == doc_type)
                if component:
                    stmt = stmt.where(DocumentChunk.component == component)
                allowed = set(db.scalars(stmt))

            dense = self._dense_search(query, equipment_type, doc_type, component) if mode != "bm25" else []
            keyword = self._keyword_search(query, allowed) if mode != "dense" else []

            scores: dict[int, dict[str, float | int | None]] = {}
            for name, ranking in (("dense", dense), ("bm25", keyword)):
                for rank, (chunk_id, score) in enumerate(ranking, start=1):
                    entry = scores.setdefault(chunk_id, {"dense": None, "dense_rank": None, "bm25": None, "bm25_rank": None, "rrf": 0.0, "rerank": None})
                    entry[name], entry[f"{name}_rank"] = round(score, 4), rank
                    entry["rrf"] = round(float(entry["rrf"]) + 1.0 / (RRF_K + rank), 5)  # type: ignore[arg-type]
            ordered = sorted(scores, key=lambda cid: -float(scores[cid]["rrf"]))  # type: ignore[arg-type]

            pool = ordered[: max(RERANK_POOL, top_k)]
            rows = {
                chunk.id: (chunk, document)
                for chunk, document in db.execute(
                    select(DocumentChunk, Document).join(Document, Document.id == DocumentChunk.document_id)
                    .where(DocumentChunk.id.in_(pool))
                )
            }
            pool = [cid for cid in pool if cid in rows]  # drop anything deleted since indexing

            if mode == "hybrid_rerank" and pool and (reranker := self._cross_encoder()) is not None:
                with self._lock:
                    logits = reranker.predict([(query, f"{rows[cid][1].title} | {rows[cid][0].heading}\n{rows[cid][0].text}") for cid in pool])
                for cid, logit in zip(pool, logits, strict=True):
                    scores[cid]["rerank"] = round(1 / (1 + math.exp(-float(logit))), 4)
                pool.sort(key=lambda cid: -float(scores[cid]["rerank"]))  # type: ignore[arg-type]

            return [
                Hit(
                    chunk_id=cid, document_id=rows[cid][1].id, title=rows[cid][1].title, filename=rows[cid][1].filename,
                    doc_type=rows[cid][1].doc_type, equipment_type=rows[cid][1].equipment_type,
                    heading=rows[cid][0].heading, page=rows[cid][0].page, component=rows[cid][0].component,
                    text=rows[cid][0].text, scores=scores[cid],
                )
                for cid in pool[:top_k]
            ]

    def rebuild(self) -> int:
        """Recreate the vector collection from the passages stored in SQL. Passage ids are
        unchanged, so stored citations stay valid."""
        from qdrant_client.http import models

        with self._lock:
            if self._dense() is None:
                raise RuntimeError(self._dense_error or "dense retrieval unavailable")
            self._client.delete_collection(COLLECTION)  # type: ignore[union-attr]
            self._client.create_collection(  # type: ignore[union-attr]
                COLLECTION, vectors_config=models.VectorParams(size=EMBEDDING_SIZE, distance=models.Distance.COSINE))
            self._bm25_dirty = True
            total = 0
            with self._session_factory() as db:
                for document in db.scalars(select(Document)):
                    chunks = list(document.chunks)
                    self.add(document, chunks)
                    total += len(chunks)
            return total

    def close(self) -> None:
        with self._lock:
            if self._client is not None:
                self._client.close()
            self._client = self._store = None


_index: KnowledgeIndex | None = None


def get_index() -> KnowledgeIndex:
    """Process-wide index. Embedded Qdrant allows one process to hold the store, so only
    the API process (or a CLI run while the API is stopped) should open it."""
    global _index
    if _index is None:
        from app.database.session import SessionLocal

        _index = KnowledgeIndex(SessionLocal)
    return _index
