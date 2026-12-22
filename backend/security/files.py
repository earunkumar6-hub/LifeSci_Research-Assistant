import re
from pathlib import Path

from fastapi import HTTPException, UploadFile

from backend.config import get_settings


def _safe_segment(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value or ""):
        raise HTTPException(400, "Invalid identifier")
    return value


def paper_path(project_id: str, paper_id: str) -> Path:
    """Server-generated storage path: data/papers/<project>/<paper>.pdf. Never uses client filenames."""
    base = Path(get_settings().PAPERS_DIR).resolve()
    path = (base / _safe_segment(project_id) / f"{_safe_segment(paper_id)}.pdf").resolve()
    if base not in path.parents:
        raise HTTPException(400, "Invalid path")
    return path


async def read_validated_pdf(file: UploadFile) -> bytes:
    limit = get_settings().MAX_UPLOAD_MB * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"File exceeds {get_settings().MAX_UPLOAD_MB} MB limit")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(415, "Only PDF files are accepted")
    return data
