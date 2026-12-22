"""PubMed Central: open-access subset search and legal full-text retrieval."""
from lxml import etree

from backend.connectors.base import PaperRecord, get, strip_tags, to_int
from backend.connectors.pubmed import EUTILS, date_params, ncbi_params


async def search(query: str, limit: int = 20, filters: dict | None = None) -> list[PaperRecord]:
    data = await get(f"{EUTILS}/esearch.fcgi", ncbi_params(
        db="pmc", term=f'({query}) AND "open access"[filter]', retmax=limit, retmode="json", **date_params(filters or {})))
    ids = data["esearchresult"]["idlist"]
    if not ids:
        return []
    summ = await get(f"{EUTILS}/esummary.fcgi", ncbi_params(db="pmc", id=",".join(ids), retmode="json"))
    out = []
    for uid in summ["result"].get("uids", []):
        d = summ["result"][uid]
        aid = {x["idtype"]: x["value"] for x in d.get("articleids", [])}
        pmcid = aid.get("pmcid") or f"PMC{uid}"
        out.append(PaperRecord(
            title=strip_tags(d.get("title")) or "",
            source="PMC",
            authors=[a["name"] for a in d.get("authors", []) if a.get("name")],
            journal=d.get("fulljournalname") or d.get("source"),
            year=to_int(d.get("pubdate")),
            doi=(aid.get("doi") or "").lower() or None,
            pmid=aid.get("pmid") if aid.get("pmid") not in (None, "0") else None,
            pmcid=pmcid,
            oa_status="open",
            oa_url=f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/",
            url=f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/",
            full_text_available=True,
        ))
    return out


async def fetch_fulltext(pmcid: str) -> dict[str, str] | None:
    """Returns {section_title: text} from the PMC open-access XML, or None if not available."""
    try:
        xml = await get(f"{EUTILS}/efetch.fcgi", ncbi_params(db="pmc", id=pmcid.replace("PMC", ""), retmode="xml"), as_json=False)
        root = etree.fromstring(xml.encode())
    except Exception:  # noqa: BLE001
        return None
    body = root.find(".//body")
    if body is None:
        return None
    sections: dict[str, str] = {}
    for sec in body.findall("sec"):
        title = "".join(sec.findtext("title") or "").strip() or "body"
        text = " ".join(" ".join(p.itertext()).strip() for p in sec.iter("p"))
        if text:
            sections[title] = (sections.get(title, "") + " " + text).strip()
    return sections or None
