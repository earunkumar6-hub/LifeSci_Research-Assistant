from urllib.parse import quote

from backend.connectors.base import PaperRecord, clean_doi, get, strip_tags, to_int

BASE = "https://doaj.org/api/search/articles"


def parse(bib: dict) -> PaperRecord:
    doi = next((i["id"] for i in bib.get("identifier", []) if i.get("type") == "doi"), None)
    link = next((l.get("url") for l in bib.get("link", []) if l.get("type") == "fulltext"), None)
    journal = bib.get("journal") or {}
    return PaperRecord(
        title=strip_tags(bib.get("title")) or "",
        source="DOAJ",
        authors=[a["name"] for a in bib.get("author", []) if a.get("name")],
        affiliations=list(dict.fromkeys(a["affiliation"] for a in bib.get("author", []) if a.get("affiliation")))[:10],
        journal=journal.get("title"),
        year=to_int(bib.get("year")),
        abstract=strip_tags(bib.get("abstract")),
        keywords=bib.get("keywords", []),
        publication_type="journal-article",
        doi=clean_doi(doi),
        oa_status="open",  # DOAJ only indexes open-access journals
        oa_url=link,
        url=link,
        language=(journal.get("language") or [None])[0],
        full_text_available=bool(link),
    )


async def search(query: str, limit: int = 20, filters: dict | None = None) -> list[PaperRecord]:
    f = filters or {}
    q = query
    if f.get("year_from") or f.get("year_to"):
        q += f" AND bibjson.year:[{f.get('year_from') or 1800} TO {f.get('year_to') or 3000}]"
    data = await get(f"{BASE}/{quote(q)}", {"pageSize": limit})
    return [parse(r["bibjson"]) for r in data.get("results", [])]
