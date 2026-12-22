import secrets

from fastapi import Header, HTTPException, Query

from backend.config import get_settings


def require_token(authorization: str | None = Header(default=None), token: str | None = Query(default=None)) -> None:
    """Single bearer token for the local MVP. `?token=` is accepted so browser download links work."""
    expected = get_settings().API_TOKEN
    supplied = token
    if authorization and authorization.lower().startswith("bearer "):
        supplied = authorization[7:]
    if not supplied or not secrets.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing API token")
