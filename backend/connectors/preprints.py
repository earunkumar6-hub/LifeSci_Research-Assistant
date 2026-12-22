"""bioRxiv / medRxiv.

The bioRxiv API (api.biorxiv.org) has no keyword search, so topic search goes through Europe PMC's
preprint index filtered by server; DOI lookups use the bioRxiv API directly.
"""
from backend.connectors import europe_pmc
from backend.connectors.base import PaperRecord, get, to_int


async def _search(server: str, query: str, limit: int, filters: dict | None) -> list[PaperRecord]:
    q = f'({query}) AND SRC:PPR AND PUBLISHER:"{server}"{europe_pmc._date_clause(filters or {})}'
    records = await europe_pmc.query(q, limit, source=server)
    for r in records:
        r.publication_type = "preprint"
        r.oa_status = "open"
        if r.doi:
            r.oa_url = f"https://www.{server.lower()}.org/content/{r.doi}"
            r.full_text_available = True
    return records


async def search_biorxiv(query: str, limit: int = 20, filters: dict | None = None) -> list[PaperRecord]:
    return await _search("bioRxiv", query, limit, filters)


async def search_medrxiv(query: str, limit: int = 20, filters: dict | None = None) -> list[PaperRecord]:
    return await _search("medRxiv", query, limit, filters)


async def lookup_doi(doi: str) -> PaperRecord | None:
    for server in ("biorxiv", "medrxiv"):
        try:
            data = await get(f"https://api.biorxiv.org/details/{server}/{doi}")
        except Exception:  # noqa: BLE001
            continue
        coll = data.get("collection") or []
        if coll:
            d = coll[-1]
            return PaperRecord(
                title=d.get("title", ""), source="bioRxiv" if server == "biorxiv" else "medRxiv",
                authors=[a.strip() for a in d.get("authors", "").split(";") if a.strip()],
                year=to_int(d.get("date")), abstract=d.get("abstract"), doi=doi.lower(),
                publication_type="preprint", oa_status="open",
            )
    return None
