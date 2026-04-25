"""
Report generation API routes.

POST /projects/{id}/generate-report   — kick off report generation
GET  /reports/{id}                     — get report status
GET  /reports/{id}/download            — stream PDF download
GET  /reports/{id}/evidence-map        — get evidence map
GET  /projects/{id}/reports            — list reports for a project
"""
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import db_session
from app.core.exceptions import AppError
from app.models.job import JobType
from app.models.report import ReportStatus
from app.schemas.job import JobResponse
from app.schemas.report import EvidenceMapResponse, ReportRequest, ReportResponse
from app.services.job_service import create_job
from app.services.project_service import get_project
from app.services.report_service import (
    create_report,
    get_report,
    list_reports,
    load_evidence_map,
)
from app.workers.tasks import run_generation_task

router = APIRouter(tags=["reports"])


@router.post(
    "/projects/{project_id}/generate-report",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def generate_report(
    project_id: str,
    request: ReportRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(db_session),
) -> JobResponse:
    """
    Trigger report generation for a project.
    Returns a Job to track progress. Poll GET /jobs/{job_id}.
    """
    try:
        await get_project(db, project_id)
    except AppError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)

    title = request.title or f"Research Report: {request.topic}"

    job = await create_job(
        db,
        project_id=project_id,
        job_type=JobType.REPORT_GENERATION,
        input_payload={"topic": request.topic, "title": title},
    )

    report = await create_report(
        db,
        project_id=project_id,
        job_id=job.id,
        title=title,
        topic=request.topic,
    )

    background_tasks.add_task(run_generation_task, job.id, report.id)

    return JobResponse.model_validate(job)


@router.get("/projects/{project_id}/reports", response_model=list[ReportResponse])
async def get_project_reports(
    project_id: str,
    db: AsyncSession = Depends(db_session),
) -> list[ReportResponse]:
    try:
        await get_project(db, project_id)
        reports = await list_reports(db, project_id)
        return [ReportResponse.model_validate(r) for r in reports]
    except AppError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get("/reports/{report_id}", response_model=ReportResponse)
async def get_report_status(
    report_id: str,
    db: AsyncSession = Depends(db_session),
) -> ReportResponse:
    try:
        report = await get_report(db, report_id)
        return ReportResponse.model_validate(report)
    except AppError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get("/reports/{report_id}/download")
async def download_report(
    report_id: str,
    db: AsyncSession = Depends(db_session),
) -> FileResponse:
    """Stream the generated PDF for download."""
    try:
        report = await get_report(db, report_id)
    except AppError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)

    if report.status != ReportStatus.COMPLETED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Report is not ready yet. Status: {report.status}",
        )

    if not report.pdf_path or not Path(report.pdf_path).exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="PDF file not found on disk",
        )

    safe_filename = f"report_{report_id[:8]}.pdf"
    return FileResponse(
        path=report.pdf_path,
        media_type="application/pdf",
        filename=safe_filename,
    )


@router.get("/reports/{report_id}/evidence-map", response_model=EvidenceMapResponse)
async def get_evidence_map(
    report_id: str,
    db: AsyncSession = Depends(db_session),
) -> EvidenceMapResponse:
    try:
        report = await get_report(db, report_id)
        if report.status != ReportStatus.COMPLETED:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Report not complete yet. Status: {report.status}",
            )
        return await load_evidence_map(report)
    except HTTPException:
        raise
    except AppError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
