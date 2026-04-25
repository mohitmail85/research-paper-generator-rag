"""Pydantic schemas for Document API endpoints."""
from datetime import datetime

from pydantic import BaseModel


class DocumentResponse(BaseModel):
    id: str
    project_id: str
    filename: str
    original_filename: str
    file_hash: str
    file_size_bytes: int
    status: str
    page_count: int
    chunk_count: int
    error_message: str | None
    created_at: datetime
    ingested_at: datetime | None

    model_config = {"from_attributes": True}


class IngestRequest(BaseModel):
    document_ids: list[str] | None = None  # None = ingest all pending docs in project
