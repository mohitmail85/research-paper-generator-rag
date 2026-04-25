"""
PDF parser using PyMuPDF (fitz).
Extracts text page-wise, detects headings, preserves structure.
"""
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

import fitz  # PyMuPDF

logger = logging.getLogger(__name__)

# Heading detection heuristics
_HEADING_PATTERNS = [
    re.compile(r"^(Abstract|Introduction|Background|Related Work|Methodology|Methods?|"
               r"Results?|Discussion|Conclusion|References?|Appendix)\s*$", re.IGNORECASE),
    re.compile(r"^(\d+\.?\s+[A-Z][A-Za-z\s]{2,60})$"),   # "1. Introduction"
    re.compile(r"^([A-Z][A-Z\s]{4,60})$"),                  # ALL CAPS heading
]


@dataclass
class ParsedPage:
    page_number: int  # 1-indexed
    text: str
    heading: str | None = None
    word_count: int = 0


@dataclass
class ParsedDocument:
    doc_id: str
    source_filename: str
    total_pages: int
    pages: list[ParsedPage] = field(default_factory=list)

    @property
    def full_text(self) -> str:
        return "\n\n".join(p.text for p in self.pages if p.text.strip())

    @property
    def word_count(self) -> int:
        return sum(p.word_count for p in self.pages)


def _detect_heading(text: str) -> str | None:
    """
    Return the first line of `text` as a heading if it matches heuristics.
    Returns None if no heading detected.
    """
    first_line = text.strip().split("\n")[0].strip()
    if not first_line or len(first_line) > 150:
        return None
    for pattern in _HEADING_PATTERNS:
        if pattern.match(first_line):
            return first_line
    return None


def _extract_page_heading(page: fitz.Page) -> str | None:
    """
    Use PyMuPDF font-size heuristic to detect headings.
    The largest font text on a page is likely a heading.
    """
    blocks = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)["blocks"]
    max_size = 0.0
    heading_candidate = ""

    for block in blocks:
        if block.get("type") != 0:  # 0 = text block
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                size = span.get("size", 0)
                text = span.get("text", "").strip()
                if size > max_size and text and len(text) > 3:
                    max_size = size
                    heading_candidate = text

    # Only treat as heading if font is noticeably larger than body (heuristic: > 13pt)
    if max_size > 13 and heading_candidate:
        return heading_candidate[:200]
    return None


def parse_pdf(file_path: Path, doc_id: str, source_filename: str) -> ParsedDocument:
    """
    Parse a PDF file into a ParsedDocument.
    Extracts text and attempts heading detection per page.
    """
    doc = fitz.open(str(file_path))
    pages: list[ParsedPage] = []
    current_heading: str | None = None

    logger.info(
        "pdf_parse_start",
        extra={"source_filename": source_filename, "pages": doc.page_count},
    )

    for page_num in range(doc.page_count):
        page = doc[page_num]
        text = page.get_text("text")

        if not text.strip():
            # Skip blank pages
            pages.append(ParsedPage(
                page_number=page_num + 1,
                text="",
                heading=current_heading,
                word_count=0,
            ))
            continue

        # Try font-size based heading detection first, then pattern matching
        page_heading = _extract_page_heading(page) or _detect_heading(text)
        if page_heading:
            current_heading = page_heading

        word_count = len(text.split())
        pages.append(ParsedPage(
            page_number=page_num + 1,
            text=text,
            heading=current_heading,
            word_count=word_count,
        ))

    doc.close()

    parsed = ParsedDocument(
        doc_id=doc_id,
        source_filename=source_filename,
        total_pages=len(pages),
        pages=pages,
    )

    logger.info(
        "pdf_parse_complete",
        extra={
            "source_filename": source_filename,
            "pages": parsed.total_pages,
            "words": parsed.word_count,
        },
    )
    return parsed
