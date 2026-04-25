"""Job tracking service."""
import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models.job import Job, JobStatus, JobType


async def create_job(
    db: AsyncSession,
    project_id: str,
    job_type: str,
    input_payload: dict[str, Any] | None = None,
) -> Job:
    job = Job(
        project_id=project_id,
        job_type=job_type,
        status=JobStatus.PENDING,
        input_payload=json.dumps(input_payload) if input_payload else None,
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)
    return job


async def get_job(db: AsyncSession, job_id: str) -> Job:
    result = await db.execute(select(Job).where(Job.id == job_id))
    job = result.scalar_one_or_none()
    if not job:
        raise NotFoundError("Job", job_id)
    return job


async def mark_job_running(db: AsyncSession, job: Job) -> None:
    job.status = JobStatus.RUNNING
    job.started_at = datetime.now(timezone.utc)
    await db.commit()


async def mark_job_completed(
    db: AsyncSession, job: Job, result_path: str | None = None
) -> None:
    job.status = JobStatus.COMPLETED
    job.completed_at = datetime.now(timezone.utc)
    if result_path:
        job.result_path = result_path
    await db.commit()


async def mark_job_failed(db: AsyncSession, job: Job, error: str) -> None:
    job.status = JobStatus.FAILED
    job.completed_at = datetime.now(timezone.utc)
    job.error_message = error[:2000]
    await db.commit()


async def list_jobs(db: AsyncSession, project_id: str) -> list[Job]:
    result = await db.execute(
        select(Job)
        .where(Job.project_id == project_id)
        .order_by(Job.created_at.desc())
    )
    return list(result.scalars().all())
