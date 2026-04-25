"""
Project and Document API routes.

POST /projects                     — create project
GET  /projects                     — list projects
GET  /projects/{id}                — get project
PUT  /projects/{id}                — update project
DELETE /projects/{id}              — delete project
POST /projects/{id}/upload         — upload PDF
GET  /projects/{id}/documents      — list documents
POST /projects/{id}/ingest         — trigger ingestion job
"""
from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import db_session
from app.core.exceptions import AppError
from app.models.job import JobType
from app.schemas.document import DocumentResponse, IngestRequest
from app.schemas.job import JobResponse
from app.schemas.project import ProjectCreate, ProjectResponse, ProjectUpdate
from app.services.document_service import (
    get_pending_documents,
    list_documents,
    upload_document,
)
from app.services.job_service import create_job, list_jobs
from app.services.project_service import (
    create_project,
    delete_project,
    get_project,
    get_project_response,
    list_projects,
    update_project,
)
from app.workers.tasks import run_ingestion_task

router = APIRouter(prefix="/projects", tags=["projects"])

_MAX_PDF_SIZE_MB = 100
_ALLOWED_TYPES = {"application/pdf", "application/octet-stream"}


# ── Projects ─────────────────────────────────────────────────────────────────

@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def create_new_project(
    data: ProjectCreate,
    db: AsyncSession = Depends(db_session),
) -> ProjectResponse:
    project = await create_project(db, data)
    return await get_project_response(db, project)


@router.get("", response_model=list[ProjectResponse])
async def get_projects(
    skip: int = 0,
    limit: int = 50,
    db: AsyncSession = Depends(db_session),
) -> list[ProjectResponse]:
    projects = await list_projects(db, skip=skip, limit=limit)
    return [await get_project_response(db, p) for p in projects]


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_single_project(
    project_id: str,
    db: AsyncSession = Depends(db_session),
) -> ProjectResponse:
    try:
        project = await get_project(db, project_id)
        return await get_project_response(db, project)
    except AppError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.put("/{project_id}", response_model=ProjectResponse)
async def update_existing_project(
    project_id: str,
    data: ProjectUpdate,
    db: AsyncSession = Depends(db_session),
) -> ProjectResponse:
    try:
        project = await update_project(db, project_id, data)
        return await get_project_response(db, project)
    except AppError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_existing_project(
    project_id: str,
    db: AsyncSession = Depends(db_session),
) -> None:
    try:
        await delete_project(db, project_id)
    except AppError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


# ── Documents ─────────────────────────────────────────────────────────────────

@router.post("/{project_id}/upload", response_model=DocumentResponse, status_code=201)
async def upload_pdf(
    project_id: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(db_session),
) -> DocumentResponse:
    """Upload a PDF to a project. Returns the created Document record."""
    # Validate project exists
    try:
        await get_project(db, project_id)
    except AppError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)

    # Validate file type
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only PDF files are accepted",
        )

    file_bytes = await file.read()

    # Validate file size
    size_mb = len(file_bytes) / (1024 * 1024)
    if size_mb > _MAX_PDF_SIZE_MB:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File too large ({size_mb:.1f} MB). Max {_MAX_PDF_SIZE_MB} MB.",
        )

    try:
        doc = await upload_document(
            db=db,
            project_id=project_id,
            original_filename=file.filename or "upload.pdf",
            file_bytes=file_bytes,
        )
        return DocumentResponse.model_validate(doc)
    except AppError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@router.get("/{project_id}/documents", response_model=list[DocumentResponse])
async def get_project_documents(
    project_id: str,
    db: AsyncSession = Depends(db_session),
) -> list[DocumentResponse]:
    try:
        await get_project(db, project_id)
        docs = await list_documents(db, project_id)
        return [DocumentResponse.model_validate(d) for d in docs]
    except AppError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


# ── Ingestion ─────────────────────────────────────────────────────────────────

@router.post("/{project_id}/ingest", response_model=JobResponse, status_code=202)
async def trigger_ingestion(
    project_id: str,
    request: IngestRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(db_session),
) -> JobResponse:
    """
    Trigger ingestion for pending documents.
    Returns a Job ID to track progress via GET /jobs/{id}.
    """
    try:
        await get_project(db, project_id)
        docs = await get_pending_documents(db, project_id, request.document_ids)
    except AppError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)

    if not docs:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No pending documents found to ingest.",
        )

    doc_ids = [d.id for d in docs]
    job = await create_job(
        db,
        project_id=project_id,
        job_type=JobType.INGESTION,
        input_payload={"document_ids": doc_ids},
    )

    background_tasks.add_task(run_ingestion_task, job.id, doc_ids)

    return JobResponse.model_validate(job)


@router.get("/{project_id}/jobs", response_model=list[JobResponse])
async def get_project_jobs(
    project_id: str,
    db: AsyncSession = Depends(db_session),
) -> list[JobResponse]:
    try:
        await get_project(db, project_id)
        jobs = await list_jobs(db, project_id)
        return [JobResponse.model_validate(j) for j in jobs]
    except AppError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
