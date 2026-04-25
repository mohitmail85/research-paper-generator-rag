"""
PDF Ingestion Pipeline.

Stages:
  1. Load PDF from disk
  2. Parse text page-wise (PyMuPDF)
  3. Chunk content (section-aware + paragraph fallback)
  4. Generate embeddings (Gemini)
  5. Upsert to Qdrant
  6. Update Document record in DB
"""
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import IngestionError
from app.models.document import Document, DocumentStatus
from app.pdf.chunker import TextChunk, chunk_document
from app.pdf.parser import parse_pdf
from app.providers.base import EmbeddingProvider
from app.storage.local import get_upload_path
from app.vectorstore.base import ChunkMetadata, VectorStore

logger = logging.getLogger(__name__)


async def run_ingestion_pipeline(
    document: Document,
    db: AsyncSession,
    embedding_provider: EmbeddingProvider,
    vector_store: VectorStore,
) -> None:
    """
    Full ingestion pipeline for a single document.
    Updates document status in DB at each stage.
    Raises IngestionError on failure (caller handles DB rollback).
    """
    settings = get_settings()
    start_time = time.monotonic()

    # ---- Stage 1: Update status ----
    document.status = DocumentStatus.INGESTING
    await db.commit()

    try:
        # ---- Stage 2: Parse PDF ----
        file_path = get_upload_path(document.file_path)
        if not file_path.exists():
            raise IngestionError(f"File not found: {file_path}", detail=str(file_path))

        parse_start = time.monotonic()
        parsed_doc = parse_pdf(
            file_path=file_path,
            doc_id=document.id,
            source_filename=document.original_filename,
        )
        parse_elapsed = time.monotonic() - parse_start

        logger.info(
            "ingestion_parsed",
            extra={
                "doc_id": document.id,
                "pages": parsed_doc.total_pages,
                "words": parsed_doc.word_count,
                "elapsed_s": round(parse_elapsed, 2),
            },
        )

        # ---- Stage 3: Chunk ----
        chunk_start = time.monotonic()
        chunks: list[TextChunk] = chunk_document(
            parsed=parsed_doc,
            project_id=document.project_id,
        )
        chunk_elapsed = time.monotonic() - chunk_start

        logger.info(
            "ingestion_chunked",
            extra={
                "doc_id": document.id,
                "chunks": len(chunks),
                "elapsed_s": round(chunk_elapsed, 2),
            },
        )

        if not chunks:
            raise IngestionError("No text chunks could be extracted from PDF", detail=document.id)

        # ---- Stage 4: Embed chunks ----
        await vector_store.ensure_collection(embedding_provider.dimension())

        embed_start = time.monotonic()
        texts = [c.text for c in chunks]
        embedding_results = await embedding_provider.embed_batch(
            texts=texts,
            task_type="retrieval_document",
        )
        embed_elapsed = time.monotonic() - embed_start

        logger.info(
            "ingestion_embedded",
            extra={
                "doc_id": document.id,
                "chunks": len(chunks),
                "elapsed_s": round(embed_elapsed, 2),
            },
        )

        # ---- Stage 5: Upsert to Qdrant ----
        ingestion_ts = datetime.now(timezone.utc).isoformat()
        chunk_ids = [c.chunk_id for c in chunks]
        vectors = [er.vector for er in embedding_results]
        metadatas = [
            ChunkMetadata(
                project_id=c.project_id,
                doc_id=c.doc_id,
                source_filename=c.source_filename,
                page_number=c.page_number,
                chunk_id=c.chunk_id,
                chunk_index=c.chunk_index,
                text=c.text,
                ingestion_timestamp=ingestion_ts,
                section_heading=c.section_heading,
            )
            for c in chunks
        ]

        await vector_store.upsert_chunks(
            chunk_ids=chunk_ids,
            vectors=vectors,
            metadatas=metadatas,
        )

        # ---- Stage 6: Update Document record ----
        document.status = DocumentStatus.INGESTED
        document.page_count = parsed_doc.total_pages
        document.chunk_count = len(chunks)
        document.ingested_at = datetime.now(timezone.utc)
        await db.commit()

        total_elapsed = time.monotonic() - start_time
        logger.info(
            "ingestion_complete",
            extra={
                "doc_id": document.id,
                "pages": parsed_doc.total_pages,
                "chunks": len(chunks),
                "total_elapsed_s": round(total_elapsed, 2),
            },
        )

    except IngestionError:
        raise
    except Exception as exc:
        error_msg = str(exc)
        logger.error(
            "ingestion_failed",
            extra={"doc_id": document.id, "error": error_msg},
            exc_info=True,
        )
        document.status = DocumentStatus.FAILED
        document.error_message = error_msg[:1000]
        await db.commit()
        raise IngestionError(f"Ingestion failed for {document.id}", detail=error_msg) from exc
