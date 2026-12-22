from backend.connectors.base import PaperRecord, clean_doi, get, strip_tags, to_int

BASE = "https://www.ebi.ac.uk/europepmc/webservices/rest"


def _date_clause(filters: dict) -> str:
    if filters.get("year_from") or filters.get("year_to"):
        return f" AND PUB_YEAR:[{filters.get('year_from') or 1800} TO {filters.get('year_to') or 3000}]"
    return ""


def parse(r: dict, source: str = "Europe PMC") -> PaperRecord:
    pmcid = r.get("pmcid")
    oa = r.get("isOpenAccess") == "Y"
    oa_url = None
    for u in (r.get("fullTextUrlList") or {}).get("fullTextUrl", []):
        if u.get("availabilityCode") in ("OA", "F"):
            oa_url = u.get("url")
            break
    affs = [a.get("affiliation") for a in (r.get("authorList") or {}).get("author", []) if a.get("affiliation")]
    return PaperRecord(
        title=strip_tags(r.get("title")) or "",
        source=source,
        authors=[a.get("fullName") for a in (r.get("authorList") or {}).get("author", []) if a.get("fullName")],
        affiliations=list(dict.fromkeys(affs))[:10],
        journal=((r.get("journalInfo") or {}).get("journal") or {}).get("title")
        or (r.get("bookOrReportDetails") or {}).get("publisher"),
        year=to_int(r.get("pubYear")),
        abstract=strip_tags(r.get("abstractText")),
        keywords=(r.get("keywordList") or {}).get("keyword", []),
        publication_type=", ".join((r.get("pubTypeList") or {}).get("pubType", [])),
        doi=clean_doi(r.get("doi")),
        pmid=r.get("pmid"),
        pmcid=pmcid,
        oa_status="open" if oa else "unknown",
        oa_url=oa_url or (f"https://europepmc.org/article/PMC/{pmcid}" if pmcid and oa else None),
        url=f"https://europepmc.org/article/{r.get('source')}/{r.get('id')}",
        language=r.get("language"),
        full_text_available=bool(pmcid and oa) or r.get("inEPMC") == "Y",
    )


async def query(q: str, limit: int, source: str = "Europe PMC") -> list[PaperRecord]:
    data = await get(f"{BASE}/search", {"query": q, "format": "json", "resultType": "core", "pageSize": limit})
    return [parse(r, source) for r in data.get("resultList", {}).get("result", [])]


async def search(query_text: str, limit: int = 20, filters: dict | None = None) -> list[PaperRecord]:
    return await query(f"({query_text}){_date_clause(filters or {})}", limit)


async def lookup_pmcid(pmcid: str) -> PaperRecord | None:
    res = await query(f"PMCID:{pmcid}", 1)
    return res[0] if res else None
