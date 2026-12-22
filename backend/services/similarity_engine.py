"""Similarity Agent: hybrid lexical-semantic similarity across abstract, section, research-question and methodology embeddings.

Scores express semantic/content similarity only and must never be presented as a plagiarism percentage.
"""
from collections import defaultdict

from backend.models.database import Paper, PaperSection, PaperSimilarity
from backend.rag import vector_store
from backend.services import llm
from backend.services.paper_analyzer import index_paper
from backend.utils import text as T

DISCLAIMER = ("Similarity scores reflect semantic/content similarity between documents. "
              "They are not plagiarism percentages and say nothing about originality.")
WEIGHTS = {"abstract": 0.35, "section": 0.25, "research_question": 0.15, "methodology": 0.1, "lexical": 0.15}


def _profile(p: Paper) -> dict:
    a = p.analysis or {}
    blob = " ".join(filter(None, [p.title, p.abstract, a.get("methodology"), a.get("population")]))
    return {
        "topics": set(k.lower() for k in (p.keywords or [])) | set(T.keywords(f"{p.title} {p.abstract or ''}", 12)),
        "methods": set(T.find_terms(blob, T.METHOD_TERMS)) | ({a["study_design"]} if a.get("study_design") else set()),
        "population": set(T.find_terms(blob, T.ORGANISMS + T.POPULATION_TERMS)) | {m.group(0) for m in T.CELL_LINE_RE.finditer(blob)},
        "text": blob,
    }


def _queries(db, p: Paper) -> dict[str, list[tuple[str, str]]]:
    """Per similarity type: list of (label, query_text)."""
    a = p.analysis or {}
    q = {"abstract": [("abstract", f"{p.title}. {p.abstract or ''}")]}
    secs = db.query(PaperSection).filter(PaperSection.paper_id == p.id,
                                         PaperSection.section_type.in_(["introduction", "methods", "results", "discussion", "conclusion"])).all()
    q["section"] = [(s.section_type, s.content[:2000]) for s in secs if s.content][:5]
    if a.get("research_question") or a.get("objective"):
        q["research_question"] = [("research_question", a.get("research_question") or a.get("objective"))]
    if a.get("methodology"):
        q["methodology"] = [("methodology", a["methodology"])]
    return q


def find_similar(db, paper: Paper, scope: str = "project", top_k: int = 10, explain_with_llm: bool = True) -> dict:
    if not vector_store.has_paper(paper.id):
        index_paper(db, paper)
    where = {"project_id": paper.project_id} if scope == "project" else None
    scores: dict[str, dict[str, float]] = defaultdict(dict)
    matched: dict[str, set] = defaultdict(set)
    for stype, qs in _queries(db, paper).items():
        for label, text in qs:
            if not text.strip():
                continue
            for hit in vector_store.query(text, n=40, where=where, project_id=paper.project_id):
                pid = hit["meta"]["paper_id"]
                if pid == paper.id:
                    continue
                if hit["score"] > scores[pid].get(stype, 0):
                    scores[pid][stype] = hit["score"]
                if hit["score"] > 0.35:
                    matched[pid].add(f"{label}↔{hit['meta']['section']}")

    src = _profile(paper)
    results = []
    targets = {p.id: p for p in db.query(Paper).filter(Paper.id.in_(list(scores))).all()} if scores else {}
    for pid, s in scores.items():
        t = targets.get(pid)
        if not t:
            continue
        tp = _profile(t)
        s["lexical"] = round(T.overlap(src["text"], tp["text"]), 4)
        available = {k: v for k, v in s.items() if k in WEIGHTS}
        total_w = sum(WEIGHTS[k] for k in available)
        score = sum(WEIGHTS[k] * v for k, v in available.items()) / total_w
        best = max((k for k in available if k != "lexical"), key=lambda k: available[k], default="lexical")
        shared = {"shared_topics": sorted(src["topics"] & tp["topics"])[:10],
                  "shared_methods": sorted(src["methods"] & tp["methods"])[:10],
                  "shared_population_or_model": sorted(src["population"] & tp["population"])[:10]}
        expl = [f"Strongest match on {best.replace('_', ' ')} content ({available.get(best, 0):.2f})."]
        if shared["shared_topics"]:
            expl.append("Shared topics: " + ", ".join(shared["shared_topics"][:5]) + ".")
        if shared["shared_methods"]:
            expl.append("Shared methods: " + ", ".join(shared["shared_methods"][:5]) + ".")
        if shared["shared_population_or_model"]:
            expl.append("Shared population/model: " + ", ".join(shared["shared_population_or_model"][:5]) + ".")
        results.append({
            "paper_id": pid, "title": t.title, "authors": t.authors or [], "year": t.year, "doi": t.doi, "source": t.source,
            "similarity_score": round(score, 4), "similarity_type": best, "component_scores": available,
            "matched_sections": sorted(matched[pid])[:8], **shared, "explanation": " ".join(expl),
        })
    results.sort(key=lambda r: r["similarity_score"], reverse=True)
    results = results[:top_k]

    if explain_with_llm and results:
        payload = "\n".join(f"[{i}] {r['title']} | shared: {r['shared_topics'][:5]} {r['shared_methods'][:3]}"
                            for i, r in enumerate(results[:5]))
        ai = llm.llm_json("similarity_explanation", "Similarity Agent",
                          "Explain briefly (max 40 words each) why each candidate paper is scientifically related to the source paper. "
                          "Base it only on the given titles/abstracts. Never mention plagiarism. Return JSON {\"explanations\": {index: text}}.",
                          f"SOURCE: {paper.title}. {(paper.abstract or '')[:1200]}\nCANDIDATES:\n{payload}", paper.project_id)
        for k, v in ((ai or {}).get("explanations") or {}).items():
            if str(k).isdigit() and int(k) < len(results) and v:
                results[int(k)]["explanation"] += f" AI summary: {v}"

    db.query(PaperSimilarity).filter_by(source_paper_id=paper.id).delete()
    for r in results:
        db.add(PaperSimilarity(source_paper_id=paper.id, target_paper_id=r["paper_id"], similarity_score=r["similarity_score"],
                               similarity_type=r["similarity_type"], matched_sections=r["matched_sections"],
                               shared_topics=r["shared_topics"], shared_methods=r["shared_methods"], explanation=r["explanation"]))
    db.commit()
    return {"paper_id": paper.id, "scope": scope, "embedding_mode": vector_store.mode(), "disclaimer": DISCLAIMER, "results": results}
