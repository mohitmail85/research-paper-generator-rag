"""Document management service."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DuplicateError, NotFoundError
from app.models.document import Document, DocumentStatus
from app.storage.local import compute_file_hash, find_existing_doc, save_upload


async def upload_document(
    db: AsyncSession,
    project_id: str,
    original_filename: str,
    file_bytes: bytes,
) -> Document:
    """
    Save an uploaded PDF and register it in the database.
    Raises DuplicateError if this exact file is already in the project.
    """
    file_hash = compute_file_hash(file_bytes)

    # Idempotency check: same file hash in same project
    existing = await db.execute(
        select(Document).where(
            Document.project_id == project_id,
            Document.file_hash == file_hash,
        )
    )
    dup = existing.scalar_one_or_none()
    if dup:
        raise DuplicateError(
            f"Document already exists in this project: {original_filename} "
            f"(id={dup.id}, status={dup.status})"
        )

    file_path, stored_filename, _ = await save_upload(
        project_id=project_id,
        original_filename=original_filename,
        file_bytes=file_bytes,
    )

    doc = Document(
        project_id=project_id,
        filename=stored_filename,
        original_filename=original_filename,
        file_hash=file_hash,
        file_path=str(file_path),
        file_size_bytes=len(file_bytes),
        status=DocumentStatus.PENDING,
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)
    return doc


async def get_document(db: AsyncSession, doc_id: str) -> Document:
    result = await db.execute(select(Document).where(Document.id == doc_id))
    doc = result.scalar_one_or_none()
    if not doc:
        raise NotFoundError("Document", doc_id)
    return doc


async def list_documents(db: AsyncSession, project_id: str) -> list[Document]:
    result = await db.execute(
        select(Document)
        .where(Document.project_id == project_id)
        .order_by(Document.created_at)
    )
    return list(result.scalars().all())


async def get_pending_documents(
    db: AsyncSession, project_id: str, doc_ids: list[str] | None = None
) -> list[Document]:
    """Return documents that need ingestion (pending or failed retry)."""
    query = select(Document).where(
        Document.project_id == project_id,
        Document.status.in_([DocumentStatus.PENDING, DocumentStatus.FAILED]),
    )
    if doc_ids:
        query = query.where(Document.id.in_(doc_ids))
    result = await db.execute(query)
    return list(result.scalars().all())
