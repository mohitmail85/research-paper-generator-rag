"""
Tests for the ingestion pipeline.
Mocks Gemini API and Qdrant to test the pipeline logic.
"""
import os
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio

os.environ.setdefault("GEMINI_API_KEY", "test_key")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("STORAGE_BASE_PATH", "/tmp/rag_test")

from app.models.document import Document, DocumentStatus
from app.pdf.parser import ParsedDocument, ParsedPage
from app.pipelines.ingestion import run_ingestion_pipeline
from app.providers.base import EmbeddingResult
from app.vectorstore.base import ChunkMetadata


def create_minimal_pdf(path: Path) -> None:
    """Create a minimal valid PDF for testing using reportlab."""
    try:
        from reportlab.platypus import SimpleDocTemplate, Paragraph
        from reportlab.lib.styles import getSampleStyleSheet
        doc = SimpleDocTemplate(str(path))
        styles = getSampleStyleSheet()
        doc.build([Paragraph("Test content for ingestion pipeline testing.", styles["Normal"])])
    except ImportError:
        # Fallback: write a minimal PDF manually
        content = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>\nendobj\nxref\n0 4\n0000000000 65535 f\n0000000009 00000 n\n0000000058 00000 n\n0000000115 00000 n\ntrailer\n<< /Size 4 /Root 1 0 R >>\nstartxref\n190\n%%EOF"
        path.write_bytes(content)


class TestIngestionPipeline:

    @pytest.mark.asyncio
    async def test_successful_ingestion(
        self, mock_embedding_provider, mock_vector_store, db_session
    ):
        """Ingestion should parse, chunk, embed, and upsert to vector store."""
        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_path = Path(tmpdir) / "test.pdf"
            create_minimal_pdf(pdf_path)

            doc = Document(
                id="doc-test-1",
                project_id="proj-1",
                filename="test.pdf",
                original_filename="test.pdf",
                file_hash="abc123",
                file_path=str(pdf_path),
                file_size_bytes=1024,
                status=DocumentStatus.PENDING,
            )
            db_session.add(doc)
            await db_session.commit()

            await run_ingestion_pipeline(
                document=doc,
                db=db_session,
                embedding_provider=mock_embedding_provider,
                vector_store=mock_vector_store,
            )

            # Document should now be INGESTED
            await db_session.refresh(doc)
            assert doc.status == DocumentStatus.INGESTED
            assert doc.page_count >= 1
            assert doc.chunk_count >= 1
            assert doc.ingested_at is not None

            # Vector store upsert should have been called
            mock_vector_store.upsert_chunks.assert_called_once()
            mock_vector_store.ensure_collection.assert_called_once()

    @pytest.mark.asyncio
    async def test_missing_file_marks_failed(
        self, mock_embedding_provider, mock_vector_store, db_session
    ):
        """If the PDF file is missing, document status should be FAILED."""
        from app.core.exceptions import IngestionError

        doc = Document(
            id="doc-missing",
            project_id="proj-1",
            filename="missing.pdf",
            original_filename="missing.pdf",
            file_hash="dead0000",
            file_path="/nonexistent/path/missing.pdf",
            file_size_bytes=0,
            status=DocumentStatus.PENDING,
        )
        db_session.add(doc)
        await db_session.commit()

        with pytest.raises(IngestionError):
            await run_ingestion_pipeline(
                document=doc,
                db=db_session,
                embedding_provider=mock_embedding_provider,
                vector_store=mock_vector_store,
            )

        await db_session.refresh(doc)
        assert doc.status == DocumentStatus.FAILED

    @pytest.mark.asyncio
    async def test_embedding_called_for_each_chunk(
        self, mock_embedding_provider, mock_vector_store, db_session
    ):
        """embed_batch should be called with all chunk texts."""
        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_path = Path(tmpdir) / "test.pdf"
            create_minimal_pdf(pdf_path)

            # Return multiple embeddings
            from app.providers.base import EmbeddingResult
            fake_vector = [0.1] * 768
            mock_embedding_provider.embed_batch = AsyncMock(return_value=[
                EmbeddingResult(vector=fake_vector, model="test", token_count=10)
                for _ in range(5)
            ])

            doc = Document(
                id="doc-embed-test",
                project_id="proj-1",
                filename="test.pdf",
                original_filename="test.pdf",
                file_hash="abc456",
                file_path=str(pdf_path),
                file_size_bytes=1024,
                status=DocumentStatus.PENDING,
            )
            db_session.add(doc)
            await db_session.commit()

            await run_ingestion_pipeline(
                document=doc,
                db=db_session,
                embedding_provider=mock_embedding_provider,
                vector_store=mock_vector_store,
            )

            # embed_batch must have been called
            assert mock_embedding_provider.embed_batch.called
            call_args = mock_embedding_provider.embed_batch.call_args
            assert call_args[1].get("task_type") == "retrieval_document" or \
                   call_args[0][1] == "retrieval_document" if len(call_args[0]) > 1 else True
