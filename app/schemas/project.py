"""Pydantic schemas for Project API endpoints."""
from datetime import datetime

from pydantic import BaseModel, Field


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = Field(None, max_length=2000)
    topic: str | None = Field(None, max_length=1000, description="Primary research topic")


class ProjectUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = Field(None, max_length=2000)
    topic: str | None = Field(None, max_length=1000)


class ProjectResponse(BaseModel):
    id: str
    name: str
    description: str | None
    topic: str | None
    created_at: datetime
    updated_at: datetime
    document_count: int = 0

    model_config = {"from_attributes": True}
