from lxml import etree

from backend.config import get_settings
from backend.connectors.base import PaperRecord, get, to_int

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"


def ncbi_params(**extra) -> dict:
    s = get_settings()
    p = {"tool": s.NCBI_TOOL}
    if s.NCBI_EMAIL:
        p["email"] = s.NCBI_EMAIL
    if s.NCBI_API_KEY:
        p["api_key"] = s.NCBI_API_KEY
    return {**p, **extra}


def date_params(filters: dict) -> dict:
    if filters.get("year_from") or filters.get("year_to"):
        return {"datetype": "pdat", "mindate": filters.get("year_from") or 1800, "maxdate": filters.get("year_to") or 3000}
    return {}


def _text(el, path: str) -> str | None:
    found = el.find(path)
    return "".join(found.itertext()).strip() if found is not None else None


def parse_pubmed_xml(xml: str) -> list[PaperRecord]:
    root = etree.fromstring(xml.encode())
    out = []
    for art in root.iter("PubmedArticle"):
        cit = art.find("MedlineCitation")
        a = cit.find("Article")
        abstract = " ".join(
            ((p.get("Label") + ": ") if p.get("Label") else "") + "".join(p.itertext()).strip()
            for p in a.findall("Abstract/AbstractText")
        ) or None
        authors, affs = [], []
        for au in a.findall("AuthorList/Author"):
            name = " ".join(filter(None, [_text(au, "ForeName"), _text(au, "LastName")])) or _text(au, "CollectiveName")
            if name:
                authors.append(name)
            for af in au.findall("AffiliationInfo/Affiliation"):
                if af.text and af.text not in affs:
                    affs.append(af.text)
        ids = {i.get("IdType"): i.text for i in art.findall("PubmedData/ArticleIdList/ArticleId")}
        year = _text(a, "Journal/JournalIssue/PubDate/Year") or (_text(a, "Journal/JournalIssue/PubDate/MedlineDate") or "")[:4]
        pmcid = ids.get("pmc")
        out.append(PaperRecord(
            title=_text(a, "ArticleTitle") or "",
            source="PubMed",
            authors=authors,
            affiliations=affs[:10],
            journal=_text(a, "Journal/Title"),
            year=to_int(year),
            abstract=abstract,
            keywords=[k.text for k in cit.findall("KeywordList/Keyword") if k.text],
            publication_type=", ".join(t.text for t in a.findall("PublicationTypeList/PublicationType") if t.text),
            doi=(ids.get("doi") or "").lower() or None,
            pmid=_text(cit, "PMID"),
            pmcid=pmcid,
            oa_status="open" if pmcid else "unknown",
            oa_url=f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/" if pmcid else None,
            url=f"https://pubmed.ncbi.nlm.nih.gov/{_text(cit, 'PMID')}/",
            language=_text(a, "Language"),
            full_text_available=bool(pmcid),
        ))
    return out


async def fetch_pmids(pmids: list[str]) -> list[PaperRecord]:
    if not pmids:
        return []
    xml = await get(f"{EUTILS}/efetch.fcgi", ncbi_params(db="pubmed", id=",".join(pmids), retmode="xml"), as_json=False)
    return parse_pubmed_xml(xml)


async def search(query: str, limit: int = 20, filters: dict | None = None) -> list[PaperRecord]:
    data = await get(f"{EUTILS}/esearch.fcgi",
                     ncbi_params(db="pubmed", term=query, retmax=limit, retmode="json", sort="relevance", **date_params(filters or {})))
    return await fetch_pmids(data["esearchresult"]["idlist"])
