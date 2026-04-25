"""Report management service."""
import json
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models.report import Report, ReportStatus
from app.schemas.report import EvidenceEntry, EvidenceMapResponse, SectionEvidence


async def create_report(
    db: AsyncSession,
    project_id: str,
    job_id: str,
    title: str,
    topic: str,
) -> Report:
    report = Report(
        project_id=project_id,
        job_id=job_id,
        title=title,
        topic=topic,
        status=ReportStatus.PENDING,
    )
    db.add(report)
    await db.commit()
    await db.refresh(report)
    return report


async def get_report(db: AsyncSession, report_id: str) -> Report:
    result = await db.execute(select(Report).where(Report.id == report_id))
    report = result.scalar_one_or_none()
    if not report:
        raise NotFoundError("Report", report_id)
    return report


async def mark_report_generating(db: AsyncSession, report: Report) -> None:
    report.status = ReportStatus.GENERATING
    await db.commit()


async def mark_report_completed(
    db: AsyncSession,
    report: Report,
    pdf_path: str,
    json_path: str,
    evidence_map_path: str,
) -> None:
    report.status = ReportStatus.COMPLETED
    report.pdf_path = pdf_path
    report.json_path = json_path
    report.evidence_map_path = evidence_map_path
    report.completed_at = datetime.now(timezone.utc)
    await db.commit()


async def mark_report_failed(db: AsyncSession, report: Report, error: str) -> None:
    report.status = ReportStatus.FAILED
    report.error_message = error[:2000]
    await db.commit()


async def list_reports(db: AsyncSession, project_id: str) -> list[Report]:
    result = await db.execute(
        select(Report)
        .where(Report.project_id == project_id)
        .order_by(Report.created_at.desc())
    )
    return list(result.scalars().all())


async def load_evidence_map(report: Report) -> EvidenceMapResponse:
    """Load and parse the evidence_map.json for a completed report."""
    if not report.evidence_map_path:
        raise NotFoundError("EvidenceMap", report.id)

    with open(report.evidence_map_path, "r", encoding="utf-8") as f:
        raw = json.load(f)

    sections = []
    for section_title, entries in raw.get("sections", {}).items():
        chunks = [
            EvidenceEntry(
                chunk_id=e["chunk_id"],
                doc_id=e["doc_id"],
                source_filename=e["source_filename"],
                page_number=e["page_number"],
                section_heading=e.get("section_heading"),
                text_snippet=e.get("text_snippet", ""),
            )
            for e in entries
        ]
        sections.append(SectionEvidence(section_title=section_title, chunks=chunks))

    total = sum(len(s.chunks) for s in sections)
    return EvidenceMapResponse(
        report_id=report.id,
        topic=report.topic,
        sections=sections,
        total_chunks_used=total,
        raw=raw,
    )
