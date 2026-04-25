"""
Smart chunking strategy.
Priority:
  1. Section-aware chunking — splits at detected section boundaries
  2. Paragraph-aware fallback — splits at double newlines
  3. Character-based fallback — fixed-size sliding window with overlap
"""
import logging
import re
import uuid
from dataclasses import dataclass

from app.core.config import get_settings
from app.pdf.parser import ParsedDocument, ParsedPage

logger = logging.getLogger(__name__)

_SECTION_BOUNDARY = re.compile(
    r"\n\s*\n(?=[A-Z0-9])",  # blank line followed by capital / digit
)


@dataclass
class TextChunk:
    chunk_id: str
    chunk_index: int
    doc_id: str
    project_id: str
    source_filename: str
    page_number: int
    section_heading: str | None
    text: str
    char_count: int

    @classmethod
    def create(
        cls,
        index: int,
        doc_id: str,
        project_id: str,
        source_filename: str,
        page_number: int,
        section_heading: str | None,
        text: str,
    ) -> "TextChunk":
        return cls(
            chunk_id=str(uuid.uuid4()),
            chunk_index=index,
            doc_id=doc_id,
            project_id=project_id,
            source_filename=source_filename,
            page_number=page_number,
            section_heading=section_heading,
            text=text.strip(),
            char_count=len(text.strip()),
        )


def _split_by_chars(text: str, chunk_size: int, overlap: int) -> list[str]:
    """Sliding window character-based chunking."""
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        chunk = text[start:end]
        # Try to end on a sentence boundary
        if end < len(text):
            last_period = max(chunk.rfind(". "), chunk.rfind(".\n"))
            if last_period > chunk_size // 2:
                end = start + last_period + 1
                chunk = text[start:end]
        chunks.append(chunk)
        # Ensure start always advances to avoid infinite loops
        next_start = end - overlap
        if next_start <= start:
            next_start = start + max(chunk_size - overlap, 1)
        start = next_start
    return [c.strip() for c in chunks if c.strip()]


def _split_by_paragraphs(text: str, chunk_size: int, overlap: int) -> list[str]:
    """Split at paragraph boundaries, merging short paragraphs."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks = []
    current = ""

    for para in paragraphs:
        if len(current) + len(para) + 2 <= chunk_size:
            current = (current + "\n\n" + para).strip()
        else:
            if current:
                chunks.append(current)
            if len(para) > chunk_size:
                # Paragraph itself is too large, split by chars
                sub_chunks = _split_by_chars(para, chunk_size, overlap)
                chunks.extend(sub_chunks[:-1])
                current = sub_chunks[-1] if sub_chunks else ""
            else:
                current = para

    if current:
        chunks.append(current)

    return chunks


def chunk_document(
    parsed: ParsedDocument,
    project_id: str,
) -> list[TextChunk]:
    """
    Chunk a parsed document into TextChunk objects.
    Preserves page number and section heading per chunk.
    """
    settings = get_settings()
    chunk_size = settings.chunk_size
    overlap = settings.chunk_overlap
    max_chunks = settings.max_chunks_per_doc

    all_chunks: list[TextChunk] = []
    chunk_index = 0

    for page in parsed.pages:
        if not page.text.strip():
            continue

        # Prefer paragraph-level splitting for natural text units
        text_splits = _split_by_paragraphs(page.text, chunk_size, overlap)

        if not text_splits:
            text_splits = _split_by_chars(page.text, chunk_size, overlap)

        for split_text in text_splits:
            if not split_text.strip():
                continue

            chunk = TextChunk.create(
                index=chunk_index,
                doc_id=parsed.doc_id,
                project_id=project_id,
                source_filename=parsed.source_filename,
                page_number=page.page_number,
                section_heading=page.heading,
                text=split_text,
            )
            all_chunks.append(chunk)
            chunk_index += 1

            if chunk_index >= max_chunks:
                logger.warning(
                    "chunk_limit_reached",
                    extra={
                        "doc_id": parsed.doc_id,
                        "limit": max_chunks,
                        "page": page.page_number,
                    },
                )
                return all_chunks

    logger.info(
        "chunking_complete",
        extra={
            "doc_id": parsed.doc_id,
            "chunks": len(all_chunks),
            "pages": parsed.total_pages,
        },
    )
    return all_chunks
