"""Search Agent: topic expansion -> multi-provider search -> normalize -> dedup -> filter -> rank -> persist."""
import asyncio
import logging
import math
import re
from datetime import datetime, timezone

import numpy as np

from backend.connectors import DEFAULT_PROVIDERS, PROVIDERS, unpaywall
from backend.connectors.base import PaperRecord, get
from backend.connectors.pubmed import EUTILS, ncbi_params
from backend.models.database import Paper, Project
from backend.rag import vector_store
from backend.services import llm
from backend.utils import text as T

log = logging.getLogger(__name__)

EXPANSION_SYSTEM = """You expand a life-science research topic into literature-search inputs.
Return JSON: {"normalized_topic": str, "entities": [str], "concepts": [str], "synonyms": {concept: [str]},
"mesh_candidates": [str], "queries": [str]}.
queries: 3-4 plain boolean keyword queries (AND/OR, quotes for phrases) suitable for PubMed and Europe PMC, from specific to broad.
Do not invent entity names that are not implied by the topic."""


async def _mesh_candidates(concepts: list[str]) -> list[str]:
    """Controlled-vocabulary candidates from PubMed's automatic term mapping (per concept)."""
    async def one(c: str) -> list[str]:
        try:
            r = await get(f"{EUTILS}/esearch.fcgi", ncbi_params(db="pubmed", term=c, retmax=0, retmode="json"))
            return re.findall(r'"([^"]+)"\[MeSH Terms\]', r["esearchresult"].get("querytranslation", ""))
        except Exception as e:  # noqa: BLE001
            log.info("MeSH mapping failed for %s: %s", c, e)
            return []

    out: list[str] = []
    for terms in await asyncio.gather(*(one(c) for c in concepts[:6])):
        out += [t for t in terms if t not in out]
    return out


async def expand_topic(topic: str, project_id: str | None = None) -> dict:
    normalized = re.sub(r"\s+", " ", topic).strip()
    low = normalized.lower()
    # Heuristic: multi-word synonym keys first, then remaining meaningful tokens become concepts.
    concepts = [k for k in T.SYNONYMS if " " in k and k in low]
    rest = low
    for c in concepts:
        rest = rest.replace(c, " ")
    concepts += [t for t in T.tokens(rest) if t not in concepts]
    synonyms = {c: T.SYNONYMS.get(c, []) for c in concepts}
    exp = {
        "normalized_topic": normalized, "entities": concepts, "concepts": concepts, "synonyms": synonyms,
        "method": "heuristic",
    }
    ai = await asyncio.to_thread(llm.llm_json, "query_expansion", "Search Agent", EXPANSION_SYSTEM, f"Topic: {normalized}", project_id)
    if ai and ai.get("queries"):
        exp.update({k: ai[k] for k in ("normalized_topic", "entities", "concepts", "synonyms", "queries") if ai.get(k)})
        exp["method"] = "llm"
    exp["mesh_candidates"] = await _mesh_candidates(exp["concepts"])
    if not exp.get("queries"):
        groups = []
        for c in exp["concepts"][:5]:
            alts = [c] + list(exp["synonyms"].get(c, []))[:3]
            groups.append("(" + " OR ".join(f'"{a}"' if " " in a else a for a in alts) + ")")
        exp["queries"] = [normalized, " AND ".join(groups)] if groups else [normalized]
    exp["queries"] = exp["queries"][:4]
    return exp


def dedupe(records: list[PaperRecord]) -> list[dict]:
    """Merge records that share DOI, PMID or normalized title; union sources and fill gaps."""
    merged: list[dict] = []
    index: dict[str, int] = {}
    for r in records:
        d = r.to_dict()
        keys = [k for k in (f"doi:{d['doi']}" if d["doi"] else None, f"pmid:{d['pmid']}" if d["pmid"] else None,
                            f"t:{T.normalize_title(d['title'])}" if len(T.normalize_title(d["title"])) > 20 else None) if k]
        hit = next((index[k] for k in keys if k in index), None)
        if hit is None:
            d["sources"] = [d.pop("source")]
            merged.append(d)
            hit = len(merged) - 1
        else:
            m = merged[hit]
            if d["source"] not in m["sources"]:
                m["sources"].append(d["source"])
            for f, v in d.items():
                if f == "source":
                    continue
                if f in ("abstract",) and v and len(v) > len(m.get(f) or ""):
                    m[f] = v
                elif not m.get(f) and v:
                    m[f] = v
            if d["oa_status"] == "open":
                m["oa_status"] = "open"
            m["full_text_available"] = m["full_text_available"] or d["full_text_available"]
        for k in keys:
            index[k] = hit
    return merged


def apply_filters(papers: list[dict], f: dict) -> list[dict]:
    out = []
    for p in papers:
        y = p.get("year")
        if f.get("year_from") and (not y or y < f["year_from"]):
            continue
        if f.get("year_to") and (not y or y > f["year_to"]):
            continue
        if f.get("study_type"):
            blob = f"{p.get('publication_type')} {p.get('title')} {p.get('abstract')}".lower()
            if not any(st.lower() in blob for st in f["study_type"]):
                continue
        if f.get("journal") and f["journal"].lower() not in (p.get("journal") or "").lower():
            continue
        if f.get("author") and not any(f["author"].lower() in a.lower() for a in p.get("authors") or []):
            continue
        if f.get("source_database") and not set(f["source_database"]) & {s.lower().replace(" ", "_") for s in p["sources"]}:
            continue
        if f.get("open_access_only") and p.get("oa_status") != "open":
            continue
        if f.get("full_text_available") and not p.get("full_text_available"):
            continue
        if f.get("language") and p.get("language") and not p["language"].lower().startswith(f["language"].lower()[:2]):
            continue
        out.append(p)
    return out


def rank(papers: list[dict], topic: str, exp: dict, f: dict, project_id: str | None) -> list[dict]:
    if not papers:
        return papers
    texts = [f"{p['title']}. {(p.get('abstract') or '')[:1500]}" for p in papers]
    _, vecs = vector_store.embed([exp["normalized_topic"]] + texts, project_id)
    arr = np.array(vecs, dtype=float)
    arr /= np.linalg.norm(arr, axis=1, keepdims=True) + 1e-9
    sem = arr[1:] @ arr[0]
    terms = {t.lower() for c in exp["concepts"] for t in [c, *exp["synonyms"].get(c, [])]}
    year_now = datetime.now().year
    wanted_types = [s.lower() for s in f.get("study_type") or []]
    for p, s in zip(papers, sem):
        blob = f"{p['title']} {p.get('abstract') or ''} {' '.join(p.get('keywords') or [])}".lower()
        concepts_hit = sum(1 for c in exp["concepts"] if any(t.lower() in blob for t in [c, *exp["synonyms"].get(c, [])]))
        signals = {
            "semantic_relevance": round(float(s), 4),
            "keyword_relevance": round(concepts_hit / max(len(exp["concepts"]), 1), 4),
            "publication_recency": round(math.exp(-max(year_now - (p.get("year") or year_now - 15), 0) / 8), 4),
            "study_type_match": 1.0 if wanted_types and any(w in blob for w in wanted_types) else (0.5 if not wanted_types else 0.0),
            "source_match": round(min(len(p["sources"]) / 3, 1.0), 4),
            "full_text_availability": 1.0 if p.get("full_text_available") else 0.0,
        }
        p["ranking_signals"] = signals
        p["relevance_score"] = round(0.45 * signals["semantic_relevance"] + 0.25 * signals["keyword_relevance"]
                                     + 0.1 * signals["publication_recency"] + 0.05 * signals["study_type_match"]
                                     + 0.08 * signals["source_match"] + 0.07 * signals["full_text_availability"], 4)
        p["matched_terms"] = sorted(t for t in terms if t in blob)[:10]
    return sorted(papers, key=lambda x: x["relevance_score"], reverse=True)


async def run_search(db, project: Project, topic: str, sources: list[str] | None, filters: dict, limit_per_source: int = 15,
                     max_results: int = 60, related: bool = False) -> dict:
    sources = [s for s in (sources or DEFAULT_PROVIDERS) if s in PROVIDERS]
    exp = await expand_topic(topic, project.id)
    queries = exp["queries"][:2]  # polite to public APIs: two queries per provider

    async def one(src: str, q: str):
        try:
            return src, q, await PROVIDERS[src](q, limit_per_source, filters), None
        except Exception as e:  # noqa: BLE001
            return src, q, [], f"{type(e).__name__}: {str(e)[:200]}"

    results = await asyncio.gather(*(one(s, q) for s in sources for q in queries))
    records, per_source, errors = [], {s: 0 for s in sources}, []
    for src, q, recs, err in results:
        records.extend(recs)
        per_source[src] += len(recs)
        if err:
            errors.append({"source": src, "query": q, "error": err})

    papers = dedupe(records)
    deduped = len(papers)
    if unpaywall.enabled():
        todo = [p for p in papers if p.get("doi") and p.get("oa_status") != "open"][:25]
        for p, info in zip(todo, await asyncio.gather(*(unpaywall.lookup(p["doi"]) for p in todo))):
            if info and info["is_oa"]:
                p.update(oa_status="open", oa_url=info["oa_url"], full_text_available=bool(info["oa_url"]))
                if "Unpaywall" not in p["sources"]:
                    p["sources"].append("Unpaywall")
    papers = apply_filters(papers, filters)
    papers = await asyncio.to_thread(rank, papers, topic, exp, filters, project.id)
    papers = papers[:max_results]

    saved = persist(db, project, papers)
    meta = {
        "topic": topic, "expansion": exp, "queries_used": queries, "sources": sources, "filters": filters,
        "raw_count": len(records), "deduplicated_count": deduped, "after_filters": len(papers),
        "per_source": per_source, "errors": errors, "searched_at": datetime.now(timezone.utc).isoformat(),
        "unpaywall_enabled": unpaywall.enabled(),
    }
    if related:
        # Related-literature searches are logged separately so the project's main search methodology stays intact
        base = dict(project.search_meta or {})
        base["related_searches"] = [*base.get("related_searches", []), meta]
        project.search_meta = base
    else:
        project.research_topic = topic
        project.search_meta = {**meta, "related_searches": (project.search_meta or {}).get("related_searches", [])}
    db.commit()
    return {"meta": meta, "papers": saved}


def persist(db, project: Project, papers: list[dict]) -> list[dict]:
    existing = db.query(Paper).filter_by(project_id=project.id).all()
    by_key = {}
    for e in existing:
        for k in (e.doi and f"doi:{e.doi}", e.pmid and f"pmid:{e.pmid}", f"t:{T.normalize_title(e.title)}"):
            if k:
                by_key[k] = e
    out = []
    for p in papers:
        keys = [k for k in (p.get("doi") and f"doi:{p['doi']}", p.get("pmid") and f"pmid:{p['pmid']}", f"t:{T.normalize_title(p['title'])}") if k]
        row = next((by_key[k] for k in keys if k in by_key), None)
        fields = {k: p.get(k) for k in ("title", "doi", "pmid", "pmcid", "authors", "affiliations", "journal", "year", "abstract",
                                        "keywords", "publication_type", "oa_status", "oa_url", "url", "relevance_score")}
        fields["source"] = ", ".join(p["sources"])
        if row is None:
            row = Paper(project_id=project.id, origin="search", **fields)
            db.add(row)
        else:
            for k, v in fields.items():
                if v and (not getattr(row, k) or k in ("relevance_score", "source", "oa_status", "oa_url")):
                    setattr(row, k, v)
        row.analysis = {**(row.analysis or {}), "ranking_signals": p.get("ranking_signals"), "matched_terms": p.get("matched_terms"),
                        "full_text_available": p.get("full_text_available")}
        db.flush()
        out.append(row)
    db.commit()
    chunks = [{"id": f"{r.id}:abstract:0", "text": f"{r.title}. {r.abstract or ''}", "paper_id": r.id, "project_id": project.id,
               "section": "abstract", "page": 1, "kind": "abstract"} for r in out]
    vector_store.add_chunks(chunks, project.id)
    return [paper_summary(r) for r in out]


def paper_summary(p: Paper) -> dict:
    a = p.analysis or {}
    return {"id": p.id, "title": p.title, "authors": p.authors or [], "journal": p.journal, "year": p.year, "doi": p.doi,
            "pmid": p.pmid, "pmcid": p.pmcid, "source": p.source, "oa_status": p.oa_status, "oa_url": p.oa_url, "url": p.url,
            "abstract": p.abstract, "keywords": p.keywords or [], "publication_type": p.publication_type, "study_type": p.study_type,
            "relevance_score": p.relevance_score, "ranking_signals": a.get("ranking_signals"), "matched_terms": a.get("matched_terms"),
            "full_text_available": bool(a.get("full_text_available") or p.full_text_path or p.pmcid),
            "origin": p.origin, "theme": p.theme, "analyzed": bool(a.get("extraction_method"))}
