"""Evidence Agent: evidence extraction, evidence matrix, theme clustering and contradiction analysis."""
import itertools
import re

import numpy as np

from backend.connectors import pmc
from backend.models.database import Contradiction, Evidence, Paper, PaperSection, Project
from backend.rag import vector_store
from backend.services import llm
from backend.services.paper_analyzer import SCIENTIFIC_FIELDS, _heading_type, heuristic_fields, index_paper
from backend.utils import text as T

MATRIX_COLUMNS = ["paper", "year", "authors", "objective", "research_question", "study_design", "population_or_model",
                  "sample_size", "intervention_or_exposure", "control", "methodology", "dataset", "key_finding", "limitations",
                  "theme", "doi", "pmid", "pmcid", "source", "full_text_status"]
BATCH = 6
FULLTEXT_LIMIT = 8

BATCH_SYSTEM = """You extract structured evidence from life-science paper abstracts / excerpts.
Rules: use ONLY the provided text for each paper; null when not stated; never invent numbers; copy numbers exactly.
Each value under 40 words. key_findings: list of up to 3 short claims, each directly supported by the text.
Return JSON {"papers": {"<index>": {""" + ", ".join(f'"{f}"' for f in SCIENTIFIC_FIELDS) + "}}}"


def select_papers(db, project: Project, paper_ids: list[str] | None = None, limit: int = 30) -> list[Paper]:
    q = db.query(Paper).filter_by(project_id=project.id)
    if paper_ids:
        return q.filter(Paper.id.in_(paper_ids)).all()
    papers = q.all()
    uploaded = [p for p in papers if p.origin == "upload"]
    searched = sorted([p for p in papers if p.origin != "upload"], key=lambda p: p.relevance_score or 0, reverse=True)
    return uploaded + searched[: max(limit - len(uploaded), 0)]


def full_text_status(db, p: Paper) -> str:
    if p.origin == "upload":
        return "uploaded PDF"
    if db.query(PaperSection).filter_by(paper_id=p.id).first():
        return "full text (PMC open access)"
    if p.abstract:
        return "abstract only" + (" (OA full text available)" if p.oa_status == "open" else "")
    return "metadata only"


async def fetch_open_fulltext(db, papers: list[Paper]) -> int:
    """Retrieve legally accessible full text (PMC open-access subset) for top papers lacking sections."""
    n = 0
    for p in [p for p in papers if p.pmcid and p.origin != "upload"][:FULLTEXT_LIMIT]:
        if db.query(PaperSection).filter_by(paper_id=p.id).first():
            continue
        secs = await pmc.fetch_fulltext(p.pmcid)
        if not secs:
            continue
        for title, content in secs.items():
            kind = _heading_type(title) or next((k for k in ("methods", "results", "discussion", "conclusion", "introduction")
                                                 if k[:6] in title.lower()), "body")
            db.add(PaperSection(paper_id=p.id, section_type=kind, content=content[:20000]))
        p.full_text_path = f"pmc:{p.pmcid}"
        n += 1
    db.commit()
    return n


def _sections(db, p: Paper) -> dict[str, str]:
    out: dict[str, str] = {}
    for s in db.query(PaperSection).filter_by(paper_id=p.id).all():
        out[s.section_type] = (out.get(s.section_type, "") + " " + (s.content or "")).strip()
    if p.abstract:
        out.setdefault("abstract", p.abstract)
    return out


def _excerpt(secs: dict[str, str]) -> str:
    parts = [secs.get("abstract", "")[:1500]]
    for k in ("methods", "results", "conclusion"):
        if secs.get(k):
            parts.append(f"{k.upper()}: {secs[k][:700]}")
    return "\n".join(p for p in parts if p)


def extract_structured(db, project: Project, papers: list[Paper], force: bool = False) -> dict:
    todo = [p for p in papers if force or not (p.analysis or {}).get("extraction_method")]
    counts = {"llm": 0, "heuristic": 0}
    for i in range(0, len(todo), BATCH):
        batch = todo[i:i + BATCH]
        secs = [_sections(db, p) for p in batch]
        prompt = "\n\n".join(f"### PAPER {j}\nTITLE: {p.title}\n{_excerpt(s)}" for j, (p, s) in enumerate(zip(batch, secs)))
        ai = llm.llm_json("evidence_extraction", "Evidence Agent", BATCH_SYSTEM, prompt, project.id, max_output_tokens=3500)
        ai_papers = (ai or {}).get("papers") or {}
        for j, (p, s) in enumerate(zip(batch, secs)):
            heur = heuristic_fields(s)
            got = ai_papers.get(str(j)) or ai_papers.get(j)
            if got:
                fields = {}
                for f in SCIENTIFIC_FIELDS:
                    v = got.get(f)
                    if isinstance(v, list):
                        v = "; ".join(map(str, v))
                    fields[f] = str(v).strip() if v not in (None, "", "null") else heur.get(f)
                method = "llm"
            else:
                fields, method = heur, "heuristic"
            counts[method] += 1
            # Indexed publication type / title are more reliable than design words mentioned in body text
            meta_design = T.study_design(f"{p.publication_type or ''} {p.title}")
            if meta_design and (method == "heuristic" or not fields.get("study_design")):
                fields["study_design"] = meta_design
            p.analysis = {**(p.analysis or {}), **fields, "extraction_method": method, "sections_used": sorted(s)}
            p.study_type = fields.get("study_design") or p.study_type
            p.population = fields.get("population") or fields.get("model_organism") or fields.get("cell_line")
            p.methodology = fields.get("methodology")
            p.dataset = fields.get("dataset")
            _store_evidence(db, p, s)
        # Commit per batch: an open write transaction would lock SQLite while the next AI call logs its usage
        db.commit()
    return counts


def _store_evidence(db, p: Paper, secs: dict[str, str]) -> None:
    """Every claim is linked to a verbatim supporting sentence from the source text (traceability)."""
    db.query(Evidence).filter_by(paper_id=p.id).delete()
    findings = (p.analysis or {}).get("key_findings") or ""
    claims = [c.strip() for c in re.split(r";\s+|\n", findings) if len(c.strip()) > 15][:3]
    source_text = " ".join(secs.get(k, "") for k in ("abstract", "results", "conclusion", "discussion"))
    for c in claims:
        sent, score = T.best_supporting_sentence(c, source_text)
        db.add(Evidence(paper_id=p.id, claim=c, evidence_text=sent, section="abstract" if sent and sent in secs.get("abstract", "") else "full_text",
                        source=p.source, citation_id=p.doi or (f"PMID:{p.pmid}" if p.pmid else p.id),
                        confidence=1.0 if sent and c in sent else score))


def _kmeans(x: np.ndarray, k: int, iters: int = 30, min_size: int = 2) -> np.ndarray:
    """Spherical k-means with k-means++ seeding; clusters smaller than min_size are merged into their nearest cluster
    so single outlier records (e.g. malformed abstracts) do not become spurious 'themes'."""
    rng = np.random.default_rng(42)
    centers = [x[rng.integers(len(x))]]
    for _ in range(1, k):
        d = 1 - np.max(x @ np.array(centers).T, axis=1)
        centers.append(x[rng.choice(len(x), p=d / d.sum())] if d.sum() > 0 else x[rng.integers(len(x))])
    centers = np.array(centers)
    for _ in range(iters):
        labels = np.argmax(x @ centers.T, axis=1)
        new = np.array([x[labels == i].mean(axis=0) if np.any(labels == i) else centers[i] for i in range(k)])
        new /= np.linalg.norm(new, axis=1, keepdims=True) + 1e-9
        if np.allclose(new, centers):
            break
        centers = new
    while True:
        sizes = np.bincount(labels, minlength=len(centers))
        small = [i for i in range(len(centers)) if 0 < sizes[i] < min_size]
        alive = [i for i in range(len(centers)) if sizes[i] >= min_size]
        if not small or not alive:
            break
        for i in np.where(np.isin(labels, small))[0]:
            labels[i] = alive[int(np.argmax(x[i] @ centers[alive].T))]
    return labels


def cluster_themes(db, project: Project, papers: list[Paper]) -> list[dict]:
    if len(papers) < 3:
        for p in papers:
            p.theme = "General"
        db.commit()
        return [{"theme": "General", "paper_ids": [p.id for p in papers]}]
    _, vecs = vector_store.embed([f"{p.title}. {(p.abstract or '')[:1000]}" for p in papers], project.id)
    x = np.array(vecs, dtype=float)
    x /= np.linalg.norm(x, axis=1, keepdims=True) + 1e-9
    k = max(2, min(6, len(papers) // 4))
    labels = _kmeans(x, k)
    topic_terms = set(T.tokens(project.research_topic))
    doc_terms = [set(T.tokens(f"{p.title} {p.abstract or ''}")) for p in papers]
    clusters = []
    for c in range(k):
        idx = [i for i, l in enumerate(labels) if l == c]
        if not idx:
            continue
        members = [papers[i] for i in idx]
        # Label = terms shared by many cluster members but relatively rare elsewhere (document frequency, not raw counts)
        min_df = min(2, len(idx))
        cand = {w for i in idx for w in doc_terms[i]} - topic_terms - T.GENERIC
        scored = []
        for w in cand:
            df_in = sum(1 for i in idx if w in doc_terms[i])
            if df_in < min_df or len(w) < 4:
                continue
            df_all = sum(1 for d in doc_terms if w in d)
            scored.append((df_in / len(idx) - (df_all - df_in) / max(len(papers) - len(idx), 1), w))
        label = [w for _, w in sorted(scored, reverse=True)[:3]] or T.keywords(" ".join(f"{p.title}" for p in members), 3)
        clusters.append({"theme": " / ".join(label).title(), "paper_ids": [p.id for p in members],
                         "keywords": T.keywords(" ".join(f"{p.title} {p.abstract or ''}" for p in members), 8)})

    ai = llm.llm_json("literature_search_synthesis", "Evidence Agent",
                      "Name each cluster of papers with a concise scientific theme label (max 6 words) based only on the titles. "
                      "Return JSON {\"labels\": {index: label}}.",
                      "\n".join(f"CLUSTER {i}: " + " | ".join(p.title for p in papers if p.id in cl["paper_ids"])[:1500]
                                for i, cl in enumerate(clusters)), project.id)
    for k2, v in ((ai or {}).get("labels") or {}).items():
        if str(k2).isdigit() and int(k2) < len(clusters) and v:
            clusters[int(k2)]["theme"] = str(v)[:80]
    theme_of = {pid: cl["theme"] for cl in clusters for pid in cl["paper_ids"]}
    for p in papers:
        p.theme = theme_of.get(p.id, "General")
    db.commit()
    return clusters


def matrix_rows(db, papers: list[Paper]) -> list[dict]:
    rows = []
    for p in papers:
        a = p.analysis or {}
        rows.append({
            "paper_id": p.id, "paper": p.title, "year": p.year, "authors": "; ".join((p.authors or [])[:6]) + (" et al." if len(p.authors or []) > 6 else ""),
            "objective": a.get("objective"), "research_question": a.get("research_question"), "study_design": a.get("study_design"),
            "population_or_model": "; ".join(filter(None, [a.get("population"), a.get("model_organism"), a.get("cell_line")])) or None,
            "sample_size": a.get("sample_size"),
            "intervention_or_exposure": "; ".join(filter(None, [a.get("intervention"), a.get("exposure")])) or None,
            "control": a.get("control"), "methodology": a.get("methodology"), "dataset": a.get("dataset"),
            "key_finding": a.get("key_findings"), "limitations": a.get("limitations"), "theme": p.theme,
            "doi": p.doi, "pmid": p.pmid, "pmcid": p.pmcid, "source": p.source, "full_text_status": full_text_status(db, p),
            "extraction_method": a.get("extraction_method"),
        })
    return rows


# ---------- contradictions ----------

def direction_of_effect(text: str | None) -> str:
    t = (text or "").lower()
    if re.search(r"no (statistically )?significant (difference|effect|improvement|association|change)|did not (significantly )?"
                 r"(improve|reduce|increase|affect|differ|alter)|not significantly|no (clear )?benefit|comparable (to|with)", t):
        return "null"
    if re.search(r"(increased|higher|greater) (toxicity|mortality|adverse|side effects|risk)|worse|impaired|failed to|detrimental|harmful", t):
        return "negative"
    if re.search(r"(significantly )?(improv|enhanc|increased (survival|efficacy|uptake|accumulation|response)|reduc|inhibit|suppress"
                 r"|effective|superior|better|benefit|promot|prolong)", t):
        return "positive"
    return "unclear"


def _context(p: Paper) -> dict:
    a = p.analysis or {}
    blob = " ".join(filter(None, [a.get("population"), a.get("model_organism"), a.get("cell_line"), p.abstract]))
    return {"population": set(T.find_terms(blob, T.ORGANISMS + T.POPULATION_TERMS)) | {m.group(0).lower() for m in T.CELL_LINE_RE.finditer(blob)},
            "design": a.get("study_design") or T.study_design(p.abstract), "outcome": f"{a.get('outcomes') or ''} {a.get('key_findings') or ''}",
            "intervention": a.get("intervention") or "", "finding": a.get("key_findings") or a.get("conclusion") or ""}


def detect_contradictions(db, project: Project, papers: list[Paper], max_pairs: int = 20) -> list[dict]:
    by_theme: dict[str, list[Paper]] = {}
    for p in papers:
        by_theme.setdefault(p.theme or "General", []).append(p)
    cands = []
    for theme, members in by_theme.items():
        for a, b in itertools.combinations(members, 2):
            ca, cb = _context(a), _context(b)
            da, dbb = direction_of_effect(ca["finding"]), direction_of_effect(cb["finding"])
            if "unclear" in (da, dbb) or da == dbb:
                continue
            outcome_sim = T.overlap(ca["outcome"], cb["outcome"])
            if outcome_sim < 0.06:
                continue
            cmp = {
                "research_question": round(T.overlap((a.analysis or {}).get("research_question"), (b.analysis or {}).get("research_question")), 3),
                "population_match": bool(ca["population"] & cb["population"]) or (not ca["population"] and not cb["population"]),
                "methodology_match": ca["design"] == cb["design"],
                "intervention_similarity": round(T.overlap(ca["intervention"], cb["intervention"]), 3),
                "outcome_similarity": round(outcome_sim, 3),
                "direction_of_effect": {"a": da, "b": dbb},
            }
            same_context = cmp["population_match"] and cmp["methodology_match"]
            diffs = [n for n, ok in (("population/model", cmp["population_match"]), ("study design", cmp["methodology_match"])) if not ok]
            cands.append({
                "theme": theme, "a": a, "b": b, "comparison": cmp,
                "classification": "potential_contradiction" if same_context else "context_difference",
                "explanation": (f"Reported directions differ ({da} vs {dbb}) with comparable population and design; "
                                "may represent genuinely conflicting findings and warrants closer reading."
                                if same_context else
                                f"Reported directions differ ({da} vs {dbb}), but the studies differ in {', '.join(diffs)}; "
                                "the difference may reflect context rather than a true contradiction."),
                "score": outcome_sim + (0.3 if same_context else 0),
            })
    cands = sorted(cands, key=lambda c: c["score"], reverse=True)[:max_pairs]

    if cands:
        prompt = "\n\n".join(
            f"PAIR {i}\nA: {c['a'].title} | design: {_context(c['a'])['design']} | population: {sorted(_context(c['a'])['population'])} | "
            f"finding: {_context(c['a'])['finding'][:400]}\n"
            f"B: {c['b'].title} | design: {_context(c['b'])['design']} | population: {sorted(_context(c['b'])['population'])} | "
            f"finding: {_context(c['b'])['finding'][:400]}"
            for i, c in enumerate(cands[:8]))
        ai = llm.llm_json("contradiction_analysis", "Evidence Agent",
                          "For each pair of study findings decide: potential_contradiction (same population, methods, endpoint but "
                          "opposing results), context_difference (different populations/methods/endpoints explain the difference), or "
                          "not_conflicting. Do not classify different conclusions as contradictions without comparing population, "
                          "methods, endpoints and context. Return JSON {\"pairs\": {index: {\"classification\": str, \"explanation\": str}}}.",
                          prompt, project.id, complex_task=True)
        for k, v in ((ai or {}).get("pairs") or {}).items():
            if str(k).isdigit() and int(k) < len(cands) and isinstance(v, dict) and v.get("classification"):
                cands[int(k)]["classification"] = v["classification"]
                cands[int(k)]["explanation"] = v.get("explanation") or cands[int(k)]["explanation"]
        cands = [c for c in cands if c["classification"] != "not_conflicting"]

    # Replace old rows only after the AI call: a pending DELETE would lock SQLite while the call logs its usage
    db.query(Contradiction).filter_by(project_id=project.id).delete()
    out = []
    for c in cands:
        row = Contradiction(project_id=project.id, paper_a_id=c["a"].id, paper_b_id=c["b"].id, topic=c["theme"],
                            finding_a=_context(c["a"])["finding"][:1000], finding_b=_context(c["b"])["finding"][:1000],
                            comparison=c["comparison"], classification=c["classification"], explanation=c["explanation"])
        db.add(row)
        out.append(row)
    db.commit()
    return [contradiction_dict(db, r) for r in out]


def contradiction_dict(db, r: Contradiction) -> dict:
    a, b = db.get(Paper, r.paper_a_id), db.get(Paper, r.paper_b_id)
    return {"id": r.id, "theme": r.topic, "paper_a": {"id": a.id, "title": a.title, "year": a.year} if a else None,
            "paper_b": {"id": b.id, "title": b.title, "year": b.year} if b else None, "finding_a": r.finding_a, "finding_b": r.finding_b,
            "comparison": r.comparison, "classification": r.classification, "explanation": r.explanation}


async def build_matrix(db, project: Project, paper_ids: list[str] | None = None, limit: int = 30, force: bool = False) -> dict:
    papers = select_papers(db, project, paper_ids, limit)
    fetched = await fetch_open_fulltext(db, papers)
    counts = extract_structured(db, project, papers, force)
    for p in papers:
        if p.full_text_path and p.full_text_path.startswith("pmc:"):
            index_paper(db, p)
    themes = cluster_themes(db, project, papers)
    contradictions = detect_contradictions(db, project, papers)
    return {"columns": MATRIX_COLUMNS, "rows": matrix_rows(db, papers), "themes": themes, "contradictions": contradictions,
            "stats": {"papers": len(papers), "full_text_fetched": fetched, "extraction": counts}}
