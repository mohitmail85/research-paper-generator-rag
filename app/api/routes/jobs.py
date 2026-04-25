"""
Job status API routes.

GET /jobs/{id}   — get job status
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import db_session
from app.core.exceptions import AppError
from app.schemas.job import JobResponse
from app.services.job_service import get_job

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.get("/{job_id}", response_model=JobResponse)
async def get_job_status(
    job_id: str,
    db: AsyncSession = Depends(db_session),
) -> JobResponse:
    try:
        job = await get_job(db, job_id)
        return JobResponse.model_validate(job)
    except AppError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
