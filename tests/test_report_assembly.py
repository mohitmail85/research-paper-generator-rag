"""
Tests for report generation pipeline and PDF output.
"""
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

os.environ.setdefault("GEMINI_API_KEY", "test_key")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("STORAGE_BASE_PATH", "/tmp/rag_test")

from app.pdf.generator import ReportContent, ReportSection, generate_pdf_report
from app.pipelines.generation import (
    EvidenceMap,
    EvidenceMapEntry,
    _extract_key_findings,
    _parse_outline,
)


class TestOutlineParsing:
    def test_parses_json_array(self):
        raw = '["Introduction", "Methods", "Results", "Conclusion"]'
        titles = _parse_outline(raw)
        assert titles == ["Introduction", "Methods", "Results", "Conclusion"]

    def test_parses_json_with_markdown_fence(self):
        raw = '```json\n["Section A", "Section B"]\n```'
        titles = _parse_outline(raw)
        assert "Section A" in titles
        assert "Section B" in titles

    def test_fallback_to_line_parsing(self):
        raw = "1. Introduction\n2. Background\n3. Methods"
        titles = _parse_outline(raw)
        assert "Introduction" in titles
        assert "Background" in titles
        assert "Methods" in titles

    def test_strips_numbering(self):
        raw = "1) First Section\n2) Second Section"
        titles = _parse_outline(raw)
        assert "First Section" in titles
        assert "Second Section" in titles

    def test_empty_input_returns_empty(self):
        assert _parse_outline("") == []
        assert _parse_outline("[]") == []


class TestKeyFindingsExtraction:
    def test_extracts_first_paragraph_per_section(self):
        sections = [
            ReportSection(
                title="Introduction",
                content="First paragraph here.\n\nSecond paragraph.",
                chunk_ids=["c1"],
            ),
            ReportSection(
                title="Methods",
                content="We used X method.\n\nDetails follow.",
                chunk_ids=["c2"],
            ),
        ]
        findings = _extract_key_findings(sections)
        assert "Introduction" in findings
        assert "Methods" in findings
        assert "First paragraph here." in findings
        assert "We used X method." in findings


class TestPDFGeneration:
    def test_generates_pdf_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "test_report" / "report.pdf"
            content = ReportContent(
                title="Test Research Report",
                topic="Machine Learning in Healthcare",
                abstract="This is the abstract of our test report.",
                sections=[
                    ReportSection(
                        title="Introduction",
                        content="Introduction content paragraph one.\n\nParagraph two.",
                        chunk_ids=["c1", "c2"],
                    ),
                    ReportSection(
                        title="Methods",
                        content="We applied various methods.",
                        chunk_ids=["c3"],
                    ),
                ],
                discussion="This discussion synthesizes all findings.",
                conclusion="In summary, the study shows promising results.",
                report_id="test-report-id",
            )

            result_path = generate_pdf_report(content, output)

            assert result_path.exists()
            assert result_path.stat().st_size > 1000  # Non-trivial PDF
            assert result_path.suffix == ".pdf"

    def test_pdf_handles_special_characters(self):
        """ReportLab XML-escaping must handle &, <, > in content."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "special_chars.pdf"
            content = ReportContent(
                title="Report with & Special < Characters >",
                topic="Testing & Validation",
                abstract="Abstract with <angle brackets> and &ampersands.",
                sections=[
                    ReportSection(
                        title="Results",
                        content="Values: a < b & c > d.",
                        chunk_ids=[],
                    )
                ],
                discussion="Discussion with special chars: X & Y.",
                conclusion="Conclusion with <tags>.",
                report_id="special-id",
            )
            # Should not raise
            generate_pdf_report(content, output)
            assert output.exists()


class TestEvidenceMap:
    def test_to_dict_structure(self):
        ev = EvidenceMap(report_id="r1", topic="AI Safety")
        ev.sections["Introduction"] = [
            EvidenceMapEntry(
                chunk_id="c1",
                doc_id="d1",
                source_filename="paper1.pdf",
                page_number=3,
                section_heading="Intro",
                text_snippet="First 200 chars...",
            )
        ]

        d = ev.to_dict()
        assert d["report_id"] == "r1"
        assert d["topic"] == "AI Safety"
        assert "Introduction" in d["sections"]
        assert d["total_chunks_used"] == 1
        assert d["sections"]["Introduction"][0]["chunk_id"] == "c1"

    def test_to_dict_is_json_serializable(self):
        ev = EvidenceMap(report_id="r1", topic="Test")
        ev.sections["Methods"] = [
            EvidenceMapEntry(
                chunk_id="c2",
                doc_id="d2",
                source_filename="paper2.pdf",
                page_number=5,
                section_heading=None,
                text_snippet="Some text",
            )
        ]
        # Should not raise
        json_str = json.dumps(ev.to_dict())
        assert "c2" in json_str
