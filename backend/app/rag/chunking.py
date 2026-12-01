"""Section-aware chunking with citation metadata.

A chunk never crosses a section boundary, so its heading is always a true description of
where the text came from. Long sections are split with LangChain's recursive splitter;
tables are kept whole where they fit.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.rag.loaders import LoadedDocument

MAX_SECTION_CHARS = 1200
CHUNK_SIZE = 900
CHUNK_OVERLAP = 120

# Component vocabulary used for metadata filtering ("show me bearing procedures").
COMPONENT_KEYWORDS = {
    "bearing": ("bearing", "grease", "race"),
    "seal": ("seal", "leak"),
    "valve": ("valve",),
    "cooling": ("cooling", "coolant", "intercooler", "radiator", "overheat"),
    "drive": ("belt", "coupling", "drive", "governor"),
    "rotor": ("balanc", "imbalance", "impeller", "blade", "rotor"),
}


@dataclass
class Chunk:
    ordinal: int
    heading: str
    text: str
    page: int | None
    component: str | None

    def embedding_text(self, title: str) -> str:
        """Text sent to the embedder and the keyword index: the chunk prefixed with its
        document title and heading, so "MP-01" in a pump manual and in a fan manual are
        distinguishable."""
        return f"{title} | {self.heading}\n{self.text}"


def infer_component(heading: str, text: str) -> str | None:
    """Most frequent component family in the chunk, counting heading matches double."""
    head, body = heading.lower(), text.lower()
    scores = {
        component: sum(2 * head.count(k) + body.count(k) for k in keywords)
        for component, keywords in COMPONENT_KEYWORDS.items()
    }
    best = max(scores, key=scores.get)  # type: ignore[arg-type]
    return best if scores[best] > 0 else None


def _split(text: str) -> list[str]:
    if len(text) <= MAX_SECTION_CHARS:
        return [text]
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP, separators=["\n\n", "\n", ". ", " "]
    )
    return [part.strip() for part in splitter.split_text(text) if part.strip()]


def chunk_document(document: LoadedDocument) -> list[Chunk]:
    chunks: list[Chunk] = []
    for section in document.sections:
        for part in _split(section.text):
            if len(re.sub(r"\W", "", part)) < 20:  # skip fragments with no real content
                continue
            chunks.append(Chunk(len(chunks), section.heading, part, section.page, infer_component(section.heading, part)))
    return chunks
