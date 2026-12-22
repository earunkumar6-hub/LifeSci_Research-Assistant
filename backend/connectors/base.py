"""Shared HTTP client and the normalized paper record every connector returns."""
import html
import re
from dataclasses import asdict, dataclass, field

import httpx
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from backend.config import get_settings


@dataclass
class PaperRecord:
    title: str
    source: str
    authors: list[str] = field(default_factory=list)
    affiliations: list[str] = field(default_factory=list)
    journal: str | None = None
    year: int | None = None
    abstract: str | None = None
    keywords: list[str] = field(default_factory=list)
    publication_type: str | None = None
    doi: str | None = None
    pmid: str | None = None
    pmcid: str | None = None
    oa_status: str | None = None  # open | closed | unknown
    oa_url: str | None = None
    url: str | None = None
    language: str | None = None
    full_text_available: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def clean_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)", "", doi.strip(), flags=re.I)
    return doi.lower() or None


def to_int(value) -> int | None:
    try:
        return int(str(value)[:4])
    except (TypeError, ValueError):
        return None


def strip_tags(text: str | None) -> str | None:
    if not text:
        return text
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip())


def _retryable(e: BaseException) -> bool:
    if isinstance(e, httpx.HTTPStatusError):
        return e.response.status_code in (429, 500, 502, 503, 504)
    return isinstance(e, httpx.TransportError)


def user_agent() -> str:
    s = get_settings()
    contact = s.NCBI_EMAIL or s.UNPAYWALL_EMAIL
    return f"{s.APP_NAME}/1.0" + (f" (mailto:{contact})" if contact else "")


@retry(retry=retry_if_exception(_retryable), stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=8), reraise=True)
async def get(url: str, params: dict | None = None, as_json: bool = True, timeout: float = 30):
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=True, headers={"User-Agent": user_agent()}) as client:
        r = await client.get(url, params=params)
        try:
            r.raise_for_status()
        except httpx.HTTPStatusError as e:
            # the message embeds the request URL; keep api keys out of logs, the DB and API responses
            msg = re.sub(r"(api_key=)[^&\s'\"]+", r"\1***", str(e))
            raise httpx.HTTPStatusError(msg, request=e.request, response=e.response) from None
        return r.json() if as_json else r.text
