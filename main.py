"""
Research Paper Generator — FastAPI Application Entry Point.

Architecture:
  - FastAPI handles HTTP and background tasks
  - SQLAlchemy (async) for project/document/job/report metadata
  - Qdrant for vector storage of document chunks
  - Google Gemini for embeddings and generation
"""
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes.jobs import router as jobs_router
from app.api.routes.projects import router as projects_router
from app.api.routes.reports import router as reports_router
from app.core.config import get_settings
from app.core.exceptions import AppError
from app.core.logging_config import configure_logging
from app.db.session import init_db

# Ensure models are imported so metadata is populated before init_db()
import app.models  # noqa: F401

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application startup and shutdown lifecycle."""
    configure_logging()
    settings = get_settings()

    # Create storage directories
    for p in (settings.uploads_path, settings.reports_path, settings.parsed_path):
        p.mkdir(parents=True, exist_ok=True)

    # Initialize database tables
    await init_db()
    logger.info(
        "app_startup",
        extra={
            "env": settings.app_env,
            "llm_model": settings.gemini_llm_model,
            "embedding_model": settings.gemini_embedding_model,
        },
    )

    yield  # App is running

    logger.info("app_shutdown")


def create_app() -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title="Research Paper Generator",
        description=(
            "Document-grounded research report generator using Google Gemini. "
            "Upload PDFs, build a vector index, and generate structured research reports."
        ),
        version="1.0.0",
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
    )

    # CORS — restrict in production
    origins = ["*"] if not settings.is_production else []
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Global error handler
    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message, "type": type(exc).__name__},
        )

    @app.exception_handler(Exception)
    async def generic_error_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.error("unhandled_exception", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error", "type": "InternalError"},
        )

    # Register routers
    app.include_router(projects_router)
    app.include_router(jobs_router)
    app.include_router(reports_router)

    @app.get("/health", tags=["system"])
    async def health_check() -> dict:
        return {
            "status": "ok",
            "env": settings.app_env,
            "version": "1.0.0",
        }

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "main:app",
        host=settings.app_host,
        port=settings.app_port,
        reload=not settings.is_production,
        log_level=settings.log_level.lower(),
    )
