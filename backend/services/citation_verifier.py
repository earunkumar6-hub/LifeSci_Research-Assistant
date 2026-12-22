"""Citation Verification Agent: formatting (Vancouver/APA/Harvard/AMA/IEEE) and metadata verification against DOI/PMID/PMCID."""
import asyncio
import difflib
import re

from backend.connectors import crossref, europe_pmc, openalex, preprints, pubmed
from backend.utils.text import normalize_title

STYLES = ["Vancouver", "APA", "Harvard", "AMA", "IEEE"]


def _split(name: str) -> tuple[str, str]:
    """Return (surname, initials) for 'Jessica C. Hsu', 'Hsu JC' (PubMed style) or 'Hsu, Jessica C.'."""
    if "," in name:
        last, first = name.split(",", 1)
        return last.strip(), "".join(p[0] for p in first.split() if p[0].isalpha())
    parts = name.split()
    if not parts:
        return "", ""
    if len(parts) >= 2 and parts[-1].isupper() and len(parts[-1]) <= 3 and parts[-1].isalpha():
        return " ".join(parts[:-1]), parts[-1]
    return parts[-1], "".join(p[0] for p in parts[:-1] if p[0].isalpha())


def _authors(authors: list[str], style: str) -> str:
    names = [_split(a) for a in authors if a.strip()]
    if not names:
        return ""
    if style in ("Vancouver", "AMA"):
        shown = names if len(names) <= 6 else names[: 6 if style == "Vancouver" else 3]
        out = ", ".join(f"{last} {ini}" for last, ini in shown)
        return out + (", et al" if len(names) > 6 else "")
    if style == "IEEE":
        out = ", ".join(f"{'. '.join(ini)}. {last}" if ini else last for last, ini in names[:6])
        return out + (" et al." if len(names) > 6 else "")
    fmt = [f"{last}, {'. '.join(ini)}." if ini else last for last, ini in names[:20]]  # APA / Harvard
    if len(fmt) == 1:
        return fmt[0]
    return ", ".join(fmt[:-1]) + (", & " if style == "APA" else " and ") + fmt[-1]


def format_reference(ref: dict, style: str, n: int | None = None) -> str:
    a = _authors(ref.get("authors") or [], style)
    t = (ref.get("title") or "").rstrip(".")
    j = ref.get("journal") or ""
    y = ref.get("year") or "n.d."
    ids = ""
    if ref.get("doi"):
        ids = f" doi:{ref['doi']}" if style in ("Vancouver", "AMA") else f" https://doi.org/{ref['doi']}"
    if ref.get("pmid") and style in ("Vancouver", "AMA"):
        ids += f" PMID: {ref['pmid']}."
    if style == "Vancouver":
        s = f"{a}. {t}. {j}. {y}.{ids}"
    elif style == "AMA":
        s = f"{a}. {t}. {j}. {y}.{ids}"
    elif style == "APA":
        s = f"{a} ({y}). {t}. {j}.{ids}"
    elif style == "Harvard":
        s = f"{a} ({y}) '{t}', {j}.{ids}"
    else:  # IEEE
        s = f'{a}, "{t}," {j}, {y}.{ids}'
    s = re.sub(r"\s+\.", ".", re.sub(r"\.\.+", ".", s)).strip()
    return f"[{n}] {s}" if style == "IEEE" and n else (f"{n}. {s}" if n else s)


def in_text(ref: dict, n: int, style: str) -> str:
    if style in ("APA", "Harvard"):
        authors = ref.get("authors") or ["Anon"]
        last = _split(authors[0])[0] or "Anon"
        if len(authors) == 2:
            last += (" & " if style == "APA" else " and ") + _split(authors[1])[0]
        elif len(authors) > 2:
            last += " et al."
        return f"({last}, {ref.get('year') or 'n.d.'})"
    return f"[{n}]"


def _title_sim(a: str | None, b: str | None) -> float:
    return round(difflib.SequenceMatcher(None, normalize_title(a), normalize_title(b)).ratio(), 3)


async def _resolve(ref: dict) -> tuple[str | None, object | None]:
    if ref.get("doi"):
        rec = await crossref.lookup_doi(ref["doi"])
        if rec:
            return "doi (Crossref)", rec
        rec = await openalex.lookup_doi(ref["doi"])
        if rec:
            return "doi (OpenAlex)", rec
        if ref["doi"].startswith("10.1101/") or ref["doi"].startswith("10.64898/"):
            rec = await preprints.lookup_doi(ref["doi"])
            if rec:
                return "doi (bioRxiv/medRxiv)", rec
    if ref.get("pmid"):
        recs = await pubmed.fetch_pmids([ref["pmid"]])
        if recs:
            return "pmid (PubMed)", recs[0]
    if ref.get("pmcid"):
        rec = await europe_pmc.lookup_pmcid(ref["pmcid"])
        if rec:
            return "pmcid (Europe PMC)", rec
    return None, None


async def verify_one(ref: dict) -> dict:
    checks = {}
    if not any(ref.get(k) for k in ("doi", "pmid", "pmcid")):
        return {**_ident(ref), "status": "unverifiable", "checks": {}, "message": "No DOI, PMID or PMCID to verify against."}
    try:
        via, rec = await _resolve(ref)
    except Exception as e:  # noqa: BLE001
        return {**_ident(ref), "status": "error", "checks": {}, "message": f"Lookup failed: {e}"}
    if not rec:
        return {**_ident(ref), "status": "not_found", "checks": {}, "message": "Identifier did not resolve in any registry."}
    checks["title_similarity"] = _title_sim(ref.get("title"), rec.title)
    checks["title_match"] = checks["title_similarity"] >= 0.85
    checks["year_match"] = (not ref.get("year") or not rec.year) or abs(int(ref["year"]) - int(rec.year)) <= 1
    first = _split((ref.get("authors") or [""])[0])[0].lower()
    checks["first_author_match"] = (not first or not rec.authors) or any(first == _split(a)[0].lower() or first in a.lower()
                                                                          for a in rec.authors[:5])
    if ref.get("pmid") and rec.pmid:
        checks["pmid_match"] = ref["pmid"] == rec.pmid
    ok = all(v for k, v in checks.items() if k != "title_similarity")
    return {**_ident(ref), "status": "verified" if ok else "mismatch", "verified_via": via, "checks": checks,
            "registry_record": {"title": rec.title, "year": rec.year, "authors": rec.authors[:3], "journal": rec.journal, "doi": rec.doi},
            "message": "Metadata consistent with registry." if ok else "Metadata differs from registry record; review before use."}


def _ident(ref: dict) -> dict:
    return {k: ref.get(k) for k in ("id", "title", "doi", "pmid", "pmcid", "year")}


def find_duplicates(refs: list[dict]) -> list[list[int]]:
    groups: dict[str, list[int]] = {}
    for i, r in enumerate(refs):
        for key in (r.get("doi") and f"doi:{r['doi'].lower()}", r.get("pmid") and f"pmid:{r['pmid']}",
                    f"t:{normalize_title(r.get('title'))}" if len(normalize_title(r.get("title"))) > 20 else None):
            if key:
                groups.setdefault(key, []).append(i)
    return sorted({tuple(sorted(set(v))) for v in groups.values() if len(set(v)) > 1})


async def verify(refs: list[dict]) -> dict:
    sem = asyncio.Semaphore(4)  # stay polite with public registries

    async def guarded(r):
        async with sem:
            return await verify_one(r)

    results = await asyncio.gather(*(guarded(r) for r in refs))
    dups = find_duplicates(refs)
    counts = {s: sum(1 for r in results if r["status"] == s) for s in ("verified", "mismatch", "not_found", "unverifiable", "error")}
    overall = "verified" if counts["verified"] == len(refs) and not dups else ("partially_verified" if counts["verified"] else "unverified")
    return {"overall_status": overall, "counts": counts, "duplicates": [list(d) for d in dups], "results": results}
