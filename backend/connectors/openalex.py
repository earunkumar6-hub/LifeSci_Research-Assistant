from backend.config import get_settings
from backend.connectors.base import PaperRecord, clean_doi, get, strip_tags

BASE = "https://api.openalex.org"


def _params(**extra) -> dict:
    s = get_settings()
    p = dict(extra)
    if s.OPENALEX_API_KEY:
        p["api_key"] = s.OPENALEX_API_KEY
    if s.NCBI_EMAIL:
        p["mailto"] = s.NCBI_EMAIL
    return p


def _abstract(inv: dict | None) -> str | None:
    if not inv:
        return None
    words = sorted((pos, w) for w, positions in inv.items() for pos in positions)
    return " ".join(w for _, w in words)


def parse(w: dict) -> PaperRecord:
    ids = w.get("ids") or {}
    oa = w.get("open_access") or {}
    loc = w.get("primary_location") or {}
    affs = []
    for a in w.get("authorships", []):
        for inst in a.get("institutions", []):
            if inst.get("display_name") and inst["display_name"] not in affs:
                affs.append(inst["display_name"])
    pmid = (ids.get("pmid") or "").rstrip("/").split("/")[-1] or None
    pmcid = (ids.get("pmcid") or "").rstrip("/").split("/")[-1] or None
    return PaperRecord(
        title=strip_tags(w.get("display_name") or w.get("title")) or "",
        source="OpenAlex",
        authors=[a["author"]["display_name"] for a in w.get("authorships", []) if a.get("author", {}).get("display_name")],
        affiliations=affs[:10],
        journal=(loc.get("source") or {}).get("display_name"),
        year=w.get("publication_year"),
        abstract=_abstract(w.get("abstract_inverted_index")),
        keywords=[k.get("display_name") for k in w.get("keywords", [])[:8] if k.get("display_name")],
        publication_type=w.get("type"),
        doi=clean_doi(w.get("doi")),
        pmid=pmid,
        pmcid=pmcid if pmcid and pmcid.upper().startswith("PMC") else None,
        oa_status="open" if oa.get("is_oa") else "closed",
        oa_url=oa.get("oa_url"),
        url=w.get("id"),
        language=w.get("language"),
        full_text_available=bool(oa.get("is_oa") and oa.get("oa_url")),
    )


async def search(query: str, limit: int = 20, filters: dict | None = None) -> list[PaperRecord]:
    f = filters or {}
    flt = []
    if f.get("year_from"):
        flt.append(f"from_publication_date:{f['year_from']}-01-01")
    if f.get("year_to"):
        flt.append(f"to_publication_date:{f['year_to']}-12-31")
    if f.get("open_access_only"):
        flt.append("is_oa:true")
    params = _params(search=query, **{"per-page": limit})
    if flt:
        params["filter"] = ",".join(flt)
    data = await get(f"{BASE}/works", params)
    return [parse(w) for w in data.get("results", [])]


async def lookup_doi(doi: str) -> PaperRecord | None:
    try:
        return parse(await get(f"{BASE}/works/doi:{doi}", _params()))
    except Exception:  # noqa: BLE001
        return None
