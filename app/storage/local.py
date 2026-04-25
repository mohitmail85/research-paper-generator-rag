"""
Local filesystem storage for uploaded PDFs and generated reports.
All paths are relative to settings.storage_base_path.
"""
import hashlib
import logging
import shutil
from pathlib import Path

import aiofiles

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def _ensure_dirs() -> None:
    settings = get_settings()
    for p in (settings.uploads_path, settings.reports_path, settings.parsed_path):
        p.mkdir(parents=True, exist_ok=True)


def compute_file_hash(file_bytes: bytes) -> str:
    """SHA-256 hash of file content. Used for deduplication."""
    return hashlib.sha256(file_bytes).hexdigest()


async def save_upload(
    project_id: str,
    original_filename: str,
    file_bytes: bytes,
) -> tuple[Path, str, str]:
    """
    Save an uploaded PDF to disk.
    Returns (file_path, stored_filename, file_hash).
    """
    _ensure_dirs()
    settings = get_settings()

    file_hash = compute_file_hash(file_bytes)
    # Store as <hash>_<original_name> to make filenames unique and content-addressed
    safe_name = Path(original_filename).name.replace(" ", "_")
    stored_filename = f"{file_hash[:12]}_{safe_name}"
    dest = settings.uploads_path / project_id / stored_filename
    dest.parent.mkdir(parents=True, exist_ok=True)

    async with aiofiles.open(dest, "wb") as f:
        await f.write(file_bytes)

    logger.info(
        "file_saved",
        extra={
            "path": str(dest),
            "size_bytes": len(file_bytes),
            "hash": file_hash[:12],
        },
    )
    return dest, stored_filename, file_hash


async def save_report_file(
    report_id: str,
    filename: str,
    content: bytes | str,
) -> Path:
    """Save a generated report artifact (PDF, JSON, evidence map)."""
    _ensure_dirs()
    settings = get_settings()
    dest = settings.reports_path / report_id / filename
    dest.parent.mkdir(parents=True, exist_ok=True)

    if isinstance(content, bytes):
        async with aiofiles.open(dest, "wb") as f:
            await f.write(content)
    else:
        async with aiofiles.open(dest, "w", encoding="utf-8") as f:
            await f.write(content)

    return dest


def get_upload_path(file_path_str: str) -> Path:
    return Path(file_path_str)


def get_report_path(report_id: str, filename: str) -> Path:
    settings = get_settings()
    return settings.reports_path / report_id / filename


def file_exists(path: Path) -> bool:
    return path.exists()


def find_existing_doc(project_id: str, file_hash: str) -> Path | None:
    """Check if a file with the same hash already exists for this project."""
    settings = get_settings()
    project_dir = settings.uploads_path / project_id
    if not project_dir.exists():
        return None
    for f in project_dir.iterdir():
        if f.name.startswith(file_hash[:12]):
            return f
    return None
