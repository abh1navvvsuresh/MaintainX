"""Parse PDF, DOCX, Markdown and plain text into headed sections.

Every loader returns the same shape: a title, the page count (PDF only) and a list of
sections, each with its heading, text and page. Tables are preserved as Markdown tables
so a row never gets separated from its header during chunking.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from statistics import median

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".md", ".txt"}


@dataclass
class Section:
    heading: str
    text: str
    page: int | None = None


@dataclass
class LoadedDocument:
    title: str
    sections: list[Section]
    page_count: int | None = None


class UnsupportedDocument(ValueError):
    pass


def _table_to_markdown(rows: list[list[str | None]]) -> str:
    clean = [[(cell or "").replace("\n", " ").strip() for cell in row] for row in rows if row and any(row)]
    if not clean:
        return ""
    width = max(len(row) for row in clean)
    clean = [row + [""] * (width - len(row)) for row in clean]
    lines = ["| " + " | ".join(clean[0]) + " |", "|" + "---|" * width]
    return "\n".join(lines + ["| " + " | ".join(row) + " |" for row in clean[1:]])


class _Builder:
    """Accumulates blocks under the current heading."""

    def __init__(self, fallback_title: str) -> None:
        self.title: str | None = None
        self.fallback = fallback_title
        self.sections: list[Section] = []
        self._heading = "Introduction"
        self._parts: list[str] = []
        self._page: int | None = None

    def heading(self, text: str, level: int, page: int | None = None) -> None:
        text = text.strip()
        if not text:
            return
        if level == 1 and self.title is None:
            self.title = text
            return
        self._flush()
        self._heading, self._page = text, page

    def add(self, text: str, page: int | None = None) -> None:
        text = text.strip()
        if text:
            if not self._parts and page is not None:
                self._page = page
            self._parts.append(text)

    def _flush(self) -> None:
        if self._parts:
            self.sections.append(Section(self._heading, "\n\n".join(self._parts), self._page))
        self._parts = []

    def result(self, page_count: int | None = None) -> LoadedDocument:
        self._flush()
        return LoadedDocument(self.title or self.fallback, self.sections, page_count)


def _load_markdown(text: str, fallback: str) -> LoadedDocument:
    builder = _Builder(fallback)
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            builder.add("\n".join(paragraph))
            paragraph.clear()

    for line in text.splitlines():
        match = re.match(r"^(#{1,6})\s+(.*)$", line)
        if match:
            flush()
            builder.heading(match.group(2), len(match.group(1)))
        elif not line.strip():
            flush()
        else:
            paragraph.append(line.rstrip())
    flush()
    return builder.result()


def _load_text(text: str, fallback: str) -> LoadedDocument:
    """Plain text: a short line in capitals is treated as a heading."""
    builder = _Builder(fallback)
    first = True
    for block in re.split(r"\n\s*\n", text):
        block = block.strip("\n")
        stripped = block.strip()
        is_heading = "\n" not in stripped and 3 < len(stripped) <= 90 and stripped == stripped.upper() and any(c.isalpha() for c in stripped)
        if is_heading:
            builder.heading(stripped.capitalize() if not re.match(r"^[A-Z]{2}-\d", stripped) else stripped, 1 if first else 2)
        else:
            builder.add(block)
        first = False
    return builder.result()


def _load_docx(path: Path) -> LoadedDocument:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = docx.Document(str(path))
    builder = _Builder(path.stem)
    numbered = 0
    for child in document.element.body.iterchildren():
        if child.tag.endswith("}p"):
            paragraph = Paragraph(child, document)
            style = (paragraph.style.name or "") if paragraph.style is not None else ""
            text = paragraph.text.strip()
            if style.startswith(("Heading", "Title")):
                digits = re.findall(r"\d+", style)
                builder.heading(text, int(digits[0]) if digits else 1)
                numbered = 0
            elif style.startswith("List Number"):
                numbered += 1
                builder.add(f"{numbered}. {text}")
            elif style.startswith("List"):
                builder.add(f"- {text}")
            else:
                numbered = 0
                builder.add(text)
        elif child.tag.endswith("}tbl"):
            table = Table(child, document)
            builder.add(_table_to_markdown([[cell.text for cell in row.cells] for row in table.rows]))
    return builder.result()


def _load_pdf(path: Path) -> LoadedDocument:
    """Table-aware PDF extraction. Tables are pulled out by geometry and re-inserted at
    their vertical position; headings are detected by font size relative to body text."""
    import pdfplumber

    builder = _Builder(path.stem)
    with pdfplumber.open(str(path)) as pdf:
        sizes = [w["size"] for page in pdf.pages for w in page.extract_words(extra_attrs=["size"])]
        body_size = median(sizes) if sizes else 10.0
        for number, page in enumerate(pdf.pages, start=1):
            tables = page.find_tables()
            boxes = [t.bbox for t in tables]
            items: list[tuple[float, str, object]] = [(t.bbox[1], "table", t.extract()) for t in tables]

            lines: dict[int, list[dict]] = {}
            for word in page.extract_words(extra_attrs=["size"]):
                middle = (word["top"] + word["bottom"]) / 2
                if any(x0 <= word["x0"] <= x1 and top <= middle <= bottom for x0, top, x1, bottom in boxes):
                    continue  # belongs to a table
                lines.setdefault(round(word["top"] / 3), []).append(word)
            for words in lines.values():
                words.sort(key=lambda w: w["x0"])
                # Median, not max: a list bullet or number in a larger font must not turn a
                # body line into a heading.
                size = median(w["size"] for w in words)
                items.append((min(w["top"] for w in words), "heading" if size > body_size * 1.15 else "text", (" ".join(w["text"] for w in words), size)))

            paragraph: list[str] = []
            for _top, kind, content in sorted(items, key=lambda item: item[0]):
                if kind == "text":
                    paragraph.append(content[0])  # type: ignore[index]
                    continue
                if paragraph:
                    builder.add("\n".join(paragraph), number)
                    paragraph = []
                if kind == "heading":
                    text, size = content  # type: ignore[misc]
                    builder.heading(text, 1 if size > body_size * 1.6 else 2, number)
                else:
                    builder.add(_table_to_markdown(content), number)  # type: ignore[arg-type]
            if paragraph:
                builder.add("\n".join(paragraph), number)
        return builder.result(len(pdf.pages))


def load_document(path: Path) -> LoadedDocument:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        loaded = _load_pdf(path)
    elif suffix == ".docx":
        loaded = _load_docx(path)
    elif suffix == ".md":
        loaded = _load_markdown(path.read_text(encoding="utf-8", errors="replace"), path.stem)
    elif suffix == ".txt":
        loaded = _load_text(path.read_text(encoding="utf-8", errors="replace"), path.stem)
    else:
        raise UnsupportedDocument(f"Unsupported file type '{suffix}'")
    if not loaded.sections:
        raise UnsupportedDocument("No readable text was found in the document")
    return loaded
