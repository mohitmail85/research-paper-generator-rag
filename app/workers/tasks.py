"""
Background task implementations.
These run via FastAPI BackgroundTasks but are structured to be
trivially migrated to Celery by wrapping in @celery_app.task.

Each task:
  1. Creates its own DB session (can't share the request session)
  2. Updates Job + target model status
  3. Logs timing and outcomes
"""
import json
import logging
from dataclasses import asdict

from app.db.session import AsyncSessionLocal
from app.models.job import JobStatus
from app.pdf.generator import generate_pdf_report
from app.pipelines.generation import run_generation_pipeline
from app.pipelines.ingestion import run_ingestion_pipeline
from app.providers.gemini_embedding import get_embedding_provider
from app.providers.gemini_llm import get_llm_provider
from app.services.document_service import get_document, list_documents
from app.services.job_service import get_job, mark_job_completed, mark_job_failed, mark_job_running
from app.services.report_service import (
    get_report,
    mark_report_completed,
    mark_report_failed,
    mark_report_generating,
)
from app.storage.local import save_report_file
from app.vectorstore.qdrant_store import get_vector_store

logger = logging.getLogger(__name__)


async def run_ingestion_task(job_id: str, doc_ids: list[str]) -> None:
    """
    Background task: ingest one or more documents.
    Runs ingestion pipeline per document. Updates Job on completion.
    """
    logger.info("task_ingestion_start", extra={"job_id": job_id, "doc_ids": doc_ids})

    embedding_provider = get_embedding_provider()
    vector_store = get_vector_store()

    async with AsyncSessionLocal() as db:
        job = await get_job(db, job_id)
        await mark_job_running(db, job)

        failed_docs = []
        succeeded_docs = []

        for doc_id in doc_ids:
            try:
                doc = await get_document(db, doc_id)
                await run_ingestion_pipeline(
                    document=doc,
                    db=db,
                    embedding_provider=embedding_provider,
                    vector_store=vector_store,
                )
                succeeded_docs.append(doc_id)
            except Exception as exc:
                logger.error(
                    "task_ingestion_doc_failed",
                    extra={"doc_id": doc_id, "error": str(exc)},
                    exc_info=True,
                )
                failed_docs.append(doc_id)

        # Refresh job to get latest state
        job = await get_job(db, job_id)

        if failed_docs and not succeeded_docs:
            await mark_job_failed(
                db, job,
                f"All {len(failed_docs)} documents failed ingestion: {failed_docs}"
            )
        elif failed_docs:
            await mark_job_completed(
                db, job,
                result_path=json.dumps({
                    "succeeded": succeeded_docs,
                    "failed": failed_docs,
                }),
            )
        else:
            await mark_job_completed(
                db, job,
                result_path=json.dumps({"succeeded": succeeded_docs}),
            )

        logger.info(
            "task_ingestion_complete",
            extra={
                "job_id": job_id,
                "succeeded": len(succeeded_docs),
                "failed": len(failed_docs),
            },
        )


async def run_generation_task(job_id: str, report_id: str) -> None:
    """
    Background task: generate a research report.
    Runs full generation pipeline and exports PDF + JSON + evidence map.
    """
    logger.info(
        "task_generation_start",
        extra={"job_id": job_id, "report_id": report_id},
    )

    llm = get_llm_provider()
    embedding_provider = get_embedding_provider()
    vector_store = get_vector_store()

    async with AsyncSessionLocal() as db:
        job = await get_job(db, job_id)
        report = await get_report(db, report_id)

        await mark_job_running(db, job)
        await mark_report_generating(db, report)

        try:
            report_content, evidence_map = await run_generation_pipeline(
                report_id=report_id,
                project_id=report.project_id,
                topic=report.topic,
                title=report.title,
                llm=llm,
                embedding_provider=embedding_provider,
                vector_store=vector_store,
            )

            # ---- Export PDF ----
            from pathlib import Path
            from app.core.config import get_settings
            settings = get_settings()
            pdf_path = settings.reports_path / report_id / "report.pdf"
            generate_pdf_report(report_content, pdf_path)

            # ---- Export JSON ----
            report_dict = {
                "report_id": report_id,
                "title": report_content.title,
                "topic": report_content.topic,
                "abstract": report_content.abstract,
                "sections": [
                    {
                        "title": s.title,
                        "content": s.content,
                        "chunk_ids": s.chunk_ids,
                    }
                    for s in report_content.sections
                ],
                "discussion": report_content.discussion,
                "conclusion": report_content.conclusion,
                "generated_at": report_content.generated_at,
            }
            json_path = await save_report_file(
                report_id=report_id,
                filename="report.json",
                content=json.dumps(report_dict, indent=2, ensure_ascii=False),
            )

            # ---- Export evidence map ----
            ev_path = await save_report_file(
                report_id=report_id,
                filename="evidence_map.json",
                content=json.dumps(evidence_map.to_dict(), indent=2, ensure_ascii=False),
            )

            await mark_report_completed(
                db, report,
                pdf_path=str(pdf_path),
                json_path=str(json_path),
                evidence_map_path=str(ev_path),
            )
            await mark_job_completed(db, job, result_path=str(pdf_path))

            logger.info(
                "task_generation_complete",
                extra={
                    "report_id": report_id,
                    "sections": len(report_content.sections),
                    "pdf": str(pdf_path),
                },
            )

        except Exception as exc:
            error_msg = str(exc)
            logger.error(
                "task_generation_failed",
                extra={"report_id": report_id, "error": error_msg},
                exc_info=True,
            )
            await mark_report_failed(db, report, error_msg)
            await mark_job_failed(db, job, error_msg)
