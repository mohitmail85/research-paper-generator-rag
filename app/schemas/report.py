"""Pydantic schemas for Report API endpoints."""
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class ReportRequest(BaseModel):
    topic: str = Field(..., min_length=5, max_length=1000, description="Research topic/question")
    title: str | None = Field(None, max_length=512, description="Custom report title (optional)")


class ReportResponse(BaseModel):
    id: str
    project_id: str
    job_id: str | None
    title: str
    topic: str
    status: str
    pdf_path: str | None
    json_path: str | None
    evidence_map_path: str | None
    error_message: str | None
    created_at: datetime
    completed_at: datetime | None

    model_config = {"from_attributes": True}


class EvidenceEntry(BaseModel):
    chunk_id: str
    doc_id: str
    source_filename: str
    page_number: int
    section_heading: str | None
    text_snippet: str


class SectionEvidence(BaseModel):
    section_title: str
    chunks: list[EvidenceEntry]


class EvidenceMapResponse(BaseModel):
    report_id: str
    topic: str
    sections: list[SectionEvidence]
    total_chunks_used: int
    raw: dict[str, Any] | None = None
