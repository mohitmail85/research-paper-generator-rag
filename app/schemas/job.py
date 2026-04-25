"""Pydantic schemas for Job API endpoints."""
from datetime import datetime

from pydantic import BaseModel


class JobResponse(BaseModel):
    id: str
    project_id: str
    job_type: str
    status: str
    input_payload: str | None
    result_path: str | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None

    model_config = {"from_attributes": True}
