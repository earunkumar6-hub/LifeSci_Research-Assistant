import httpx

from backend.connectors.base import PaperRecord, clean_doi, get, strip_tags

BASE = "https://api.crossref.org"


def parse(it: dict) -> PaperRecord:
    parts = ((it.get("issued") or {}).get("date-parts") or [[None]])[0]
    authors = [" ".join(filter(None, [a.get("given"), a.get("family")])) or a.get("name", "") for a in it.get("author", [])]
    affs = [af.get("name") for a in it.get("author", []) for af in a.get("affiliation", []) if af.get("name")]
    return PaperRecord(
        title=strip_tags((it.get("title") or [""])[0]) or "",
        source="Crossref",
        authors=[a for a in authors if a],
        affiliations=list(dict.fromkeys(affs))[:10],
        journal=(it.get("container-title") or [None])[0],
        year=parts[0] if parts else None,
        abstract=strip_tags(it.get("abstract")),
        keywords=it.get("subject", []),
        publication_type=it.get("type"),
        doi=clean_doi(it.get("DOI")),
        oa_status="unknown",
        url=it.get("URL"),
        language=it.get("language"),
    )


async def search(query: str, limit: int = 20, filters: dict | None = None) -> list[PaperRecord]:
    f = filters or {}
    flt = []
    if f.get("year_from"):
        flt.append(f"from-pub-date:{f['year_from']}")
    if f.get("year_to"):
        flt.append(f"until-pub-date:{f['year_to']}")
    params = {"query": query, "rows": limit}
    if flt:
        params["filter"] = ",".join(flt)
    data = await get(f"{BASE}/works", params)
    return [parse(it) for it in data["message"]["items"]]


async def lookup_doi(doi: str) -> PaperRecord | None:
    try:
        data = await get(f"{BASE}/works/{doi}")
        return parse(data["message"])
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 404:
            return None
        raise


async def match_title(title: str, min_similarity: float = 0.92) -> PaperRecord | None:
    """Find the registry record for a title (used when a PDF does not print its DOI). Strict match only."""
    import difflib

    from backend.utils.text import normalize_title
    data = await get(f"{BASE}/works", {"query.bibliographic": title, "rows": 5})
    best, score = None, 0.0
    for it in data["message"]["items"]:
        rec = parse(it)
        s = difflib.SequenceMatcher(None, normalize_title(title), normalize_title(rec.title)).ratio()
        if s > score:
            best, score = rec, s
    return best if score >= min_similarity else None
