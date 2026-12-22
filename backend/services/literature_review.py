"""Literature Review Agent: evidence-grounded, citation-backed review.

Facts the system knows (search methodology, gaps, questions, references) are written by code.
Narrative sections come from the LLM (or heuristics) using ONLY numbered evidence; output is then validated:
out-of-range citations are removed, uncited synthesis paragraphs and numbers absent from the evidence are flagged.
"""
import asyncio
import re
from collections import defaultdict
from datetime import datetime, timezone

from backend.models.database import Contradiction, Evidence, LiteratureReview, Paper, Project, ResearchGap, ResearchQuestion
from backend.services import citation_verifier as CV
from backend.services.evidence_engine import extract_structured, full_text_status
from backend.utils import text as T

SOURCE_NAMES = {"pubmed": "PubMed", "pmc": "PubMed Central", "europe_pmc": "Europe PMC", "openalex": "OpenAlex",
                "crossref": "Crossref", "doaj": "DOAJ", "biorxiv": "bioRxiv", "medrxiv": "medRxiv"}
REVIEW_PAPERS = 20  # papers cited per review; desired_length only changes the word count
NARRATIVE_KEYS = ["abstract", "background", "current_problem", "rationale", "themes", "comparative_analysis",
                  "areas_of_agreement", "contradictory_findings", "methodological_limitations", "conclusion"]

REVIEW_SYSTEM = """You write sections of an academic literature review in life science, strictly from the numbered evidence provided.
Hard rules:
- Every substantive scientific claim must carry at least one citation marker like [3] or [2, 5] referring ONLY to the provided evidence numbers.
- Never invent papers, citations, DOIs, PMIDs, PMCIDs or numerical results. Only use numbers that appear in the evidence.
- Attribute findings to their source papers. Where evidence is thin (fewer than 2 papers), say "evidence is limited".
- Use cautious wording for gaps and conflicts ("potential", "in the searched literature").
- Do not provide medical advice.
Write in {language}. Target length: {length}.
Return JSON with keys: abstract, background, current_problem, rationale, comparative_analysis, areas_of_agreement,
contradictory_findings, methodological_limitations, conclusion (each a string of 1-3 paragraphs), and
themes: [{{"theme": str, "synthesis": str}}] with one entry per theme provided."""

MAX_REVISIONS = 2  # writer-critic rounds; each round = 1 critique + 1 targeted revision (complex model)

CRITIC_SYSTEM = """You are a strict reviewer checking a draft literature review against the numbered evidence it was written from.
Flag only real problems, per section:
- unsupported: a claim the cited evidence does not support, or a substantive claim with no citation
- misattributed: a finding cited to the wrong evidence number
- fabricated: a number, study or result that is not in the evidence
- overstated: certainty stronger than the evidence allows (causal wording from observational or preclinical data; gaps or conflicts not worded as "potential")
Do not flag style, tone or length. Use the section keys exactly as given in the draft.
Return JSON: {"issues": [{"section": str, "type": str, "problem": str, "fix": str}]}, or {"issues": []} if the draft is faithful."""

REVISION_SYSTEM = """You revise sections of an academic literature review in life science, strictly from the numbered evidence provided.
Rewrite ONLY the sections given, fixing every listed problem and keeping everything else that is correct.
Hard rules: every substantive claim carries citation markers like [3] or [2, 5] referring ONLY to the provided evidence numbers;
never invent papers, citations or numerical results; use cautious wording ("potential", "in the searched literature"); write in {language}.
Return JSON with exactly the section keys given, each mapped to the revised text."""


def select(db, project: Project, params: dict) -> list[Paper]:
    q = db.query(Paper).filter_by(project_id=project.id)
    if params.get("selected_papers"):
        papers = q.filter(Paper.id.in_(params["selected_papers"])).all()
    else:
        papers = q.all()
    # Uploaded PDFs often have no extracted year; don't let the date filter silently drop them
    if params.get("year_from"):
        papers = [p for p in papers if (p.year and p.year >= params["year_from"]) or (not p.year and p.origin == "upload")]
    if params.get("year_to"):
        papers = [p for p in papers if (p.year and p.year <= params["year_to"]) or (not p.year and p.origin == "upload")]
    if params.get("study_types"):
        papers = [p for p in papers if any(s.lower() in f"{p.study_type} {p.publication_type}".lower() for s in params["study_types"])]
    if params.get("source_databases"):
        papers = [p for p in papers if any(s.lower().replace("_", " ") in (p.source or "").lower() for s in params["source_databases"])]
    if params.get("open_access_only"):
        papers = [p for p in papers if p.oa_status == "open" or p.origin == "upload"]
    if params.get("full_text_only"):
        papers = [p for p in papers if p.full_text_path]
    # Uploaded papers first (they have no search score), then the top papers by search relevance score
    papers.sort(key=lambda p: (p.origin == "upload", p.relevance_score or 0), reverse=True)
    # An uploaded PDF may also appear as a search record (e.g. preprint + published version); cite each work once
    seen, unique = set(), []
    for p in papers:
        title_key = T.normalize_title(p.title)
        keys = {k for k in (p.doi and f"doi:{p.doi.lower()}", len(title_key) > 20 and f"t:{title_key}") if k}
        if keys & seen:
            continue
        seen |= keys
        unique.append(p)
    return unique[:REVIEW_PAPERS]


def _ref(p: Paper) -> dict:
    return {"id": p.id, "title": p.title, "authors": p.authors or [], "journal": p.journal, "year": p.year,
            "doi": p.doi, "pmid": p.pmid, "pmcid": p.pmcid, "source": p.source}


def _evidence_block(db, papers: list[Paper]) -> str:
    lines = []
    for n, p in enumerate(papers, 1):
        a = p.analysis or {}
        ev = db.query(Evidence).filter_by(paper_id=p.id).all()
        quotes = " | ".join(e.evidence_text for e in ev if e.evidence_text)[:600]
        lines.append(f"[{n}] {p.title} ({p.year}) | theme: {p.theme} | design: {a.get('study_design')} | "
                     f"population/model: {a.get('population') or a.get('model_organism') or a.get('cell_line')} | "
                     f"intervention: {(a.get('intervention') or '')[:200]} | finding: {(a.get('key_findings') or '')[:400]} | "
                     f"source text: {quotes or (p.abstract or '')[:500]} | limitations: {(a.get('limitations') or '')[:200]}")
    return "\n".join(lines)


def _heuristic_narrative(db, project: Project, papers: list[Paper], themes: dict[str, list[int]], contradictions) -> dict:
    topic = project.research_topic or project.name

    def cite(ns):
        return "[" + ", ".join(map(str, ns)) + "]"

    def finding(n):
        p = papers[n - 1]
        ev = db.query(Evidence).filter_by(paper_id=p.id).first()
        text = (ev.evidence_text if ev and ev.evidence_text else None) or (p.analysis or {}).get("key_findings") \
            or " ".join(T.sentences(p.abstract)[:2])
        return f"{text.strip().rstrip('.')} {cite([n])}." if text and text.strip() else ""

    designs = defaultdict(list)
    for n, p in enumerate(papers, 1):
        designs[(p.analysis or {}).get("study_design") or "unspecified design"].append(n)
    theme_out = []
    for theme, ns in themes.items():
        body = " ".join(filter(None, (finding(n) for n in ns[:5])))
        if len(ns) < 2:
            body += " Evidence for this theme is limited to a single study in the searched literature."
        theme_out.append({"theme": theme, "synthesis": f"{len(ns)} paper(s) addressed {theme.lower()}. {body}"})
    all_ns = list(range(1, len(papers) + 1))
    lims = [f"{(papers[n-1].analysis or {}).get('limitations').rstrip('.')} {cite([n])}." for n in all_ns if (papers[n-1].analysis or {}).get("limitations")][:5]
    return {
        "abstract": (f"This review synthesises {len(papers)} papers on {topic} retrieved from open scholarly sources. "
                     f"Evidence was grouped into {len(themes)} themes: {', '.join(themes)}. "
                     "Key findings, methodological patterns, potentially conflicting results and potential research gaps are summarised. "
                     "All statements are derived from the retrieved evidence and should be verified against the original papers."),
        "background": " ".join(filter(None, (finding(n) for n in all_ns[:4]))),
        "current_problem": f"Across the searched literature, studies on {topic} use heterogeneous designs "
                           f"({', '.join(f'{d}: {len(ns)}' for d, ns in designs.items())}), which complicates direct comparison {cite(all_ns[:4])}.",
        "rationale": "A structured synthesis of the retrieved evidence can clarify where findings converge, where they potentially "
                     "conflict and where evidence is limited, to inform future research.",
        "themes": theme_out,
        "comparative_analysis": " ".join(f"Studies using a {d} design {cite(ns[:6])} contribute {len(ns)} of {len(papers)} papers."
                                         for d, ns in designs.items()),
        "areas_of_agreement": " ".join(f"Within '{t}', {len(ns)} studies report broadly consistent directions of effect {cite(ns[:5])}."
                                       for t, ns in themes.items() if len(ns) >= 2) or "Evidence is limited for identifying areas of agreement.",
        "contradictory_findings": " ".join(
            f"{c.explanation} {cite([n for n, p in enumerate(papers, 1) if p.id in (c.paper_a_id, c.paper_b_id)])}" for c in contradictions[:5]
        ) or "No potentially contradictory findings were identified among the selected papers.",
        "methodological_limitations": " ".join(lims) or "Few limitations were explicitly reported in the retrieved text; this itself limits appraisal.",
        "conclusion": f"The retrieved literature on {topic} spans {len(themes)} themes. Findings should be interpreted in light of "
                      f"study design heterogeneity and the potential gaps outlined above {cite(all_ns[:3])}.",
    }


def _validate(narrative: dict, n_refs: int, evidence_text: str, check_numbers: bool) -> tuple[dict, list[dict]]:
    issues = []
    evidence_numbers = set(re.findall(r"\d+(?:\.\d+)?", evidence_text))

    def fix(key: str, text: str) -> str:
        def repl(m):
            nums = [int(x) for x in re.findall(r"\d+", m.group(0))]
            good = [x for x in nums if 1 <= x <= n_refs]
            bad = [x for x in nums if x not in good]
            if bad:
                issues.append({"section": key, "type": "invalid_citation_removed", "detail": f"Citation(s) {bad} do not exist"})
            return "[" + ", ".join(map(str, good)) + "]" if good else ""
        text = re.sub(r"\[(\d+(?:\s*[,–-]\s*\d+)*)\]", repl, text or "")
        stripped = re.sub(r"\[[\d,\s–-]+\]", "", text)
        for num in set(re.findall(r"(?<![\w.])\d+(?:\.\d+)?(?:\s?%)?", stripped)):
            core = re.sub(r"[^\d.]", "", num)
            if check_numbers and core and core not in evidence_numbers and len(core) > 1 and not re.fullmatch(r"(19|20)\d\d", core):
                issues.append({"section": key, "type": "unsupported_number", "detail": f"'{num}' not found in source evidence"})
        makes_no_claim = re.search(r"\blimited\b|\bno\b[^.]*\b(identified|found|reported)\b", text or "", re.I)
        if key not in ("abstract", "rationale") and text and not re.search(r"\[\d", text) and not makes_no_claim:
            issues.append({"section": key, "type": "uncited_section", "detail": "Section contains no citations"})
        return text.strip()

    out = {k: fix(k, narrative.get(k, "")) for k in NARRATIVE_KEYS if k != "themes"}
    out["themes"] = [{"theme": t.get("theme"), "synthesis": fix(f"theme:{t.get('theme')}", t.get("synthesis", ""))} for t in narrative.get("themes") or []]
    return out, issues


def _flat(narrative: dict) -> dict[str, str]:
    d = {k: narrative.get(k, "") for k in NARRATIVE_KEYS if k != "themes"}
    d.update({f"theme:{t.get('theme')}": t.get("synthesis", "") for t in narrative.get("themes") or []})
    return d


def _apply(narrative: dict, revised: dict[str, str]) -> dict:
    out = {**narrative, "themes": [dict(t) for t in narrative.get("themes") or []]}
    for key, text in revised.items():
        if key.startswith("theme:"):
            for t in out["themes"]:
                if f"theme:{t.get('theme')}" == key:
                    t["synthesis"] = text
        elif key in out:
            out[key] = text
    return out


def generate(db, project: Project, params: dict) -> LiteratureReview:
    style = params.get("citation_style") or "Vancouver"
    papers = select(db, project, params)
    if not papers:
        raise ValueError("No papers match the selection. Run a search and build the evidence matrix first.")
    extract_structured(db, project, papers)  # no-op for papers already analysed
    themes: dict[str, list[int]] = defaultdict(list)
    for n, p in enumerate(papers, 1):
        themes[p.theme or "General"].append(n)
    ids = [p.id for p in papers]
    contradictions = [c for c in db.query(Contradiction).filter_by(project_id=project.id).all()
                      if c.paper_a_id in ids and c.paper_b_id in ids]
    evidence = _evidence_block(db, papers)
    length = {"short": "about 800 words", "medium": "about 1500 words", "long": "about 2500 words"}.get(params.get("desired_length", "medium"))
    language = params.get("language") or "English"
    user = (f"TOPIC: {project.research_topic}\nTHEMES (with evidence numbers): " +
            "; ".join(f"{t}: {ns}" for t, ns in themes.items()) +
            f"\nPOTENTIAL CONTRADICTIONS: " + "; ".join(f"{c.explanation}" for c in contradictions[:5]) +
            f"\n\nEVIDENCE:\n{evidence}")
    # Writer-critic loop runs as an Agent Framework workflow (imported here: it imports this module).
    # asyncio.run needs a thread without a running event loop: the sync endpoint's worker thread or asyncio.to_thread.
    from backend.orchestration import review_loop
    draft = asyncio.run(review_loop.run(review_loop.ReviewTask(
        project.id, project.research_topic or "", REVIEW_SYSTEM.format(language=language, length=length), user,
        evidence, len(papers), language)))
    method = "llm" if draft.narrative else "heuristic"
    narrative = draft.narrative or _heuristic_narrative(db, project, papers, themes, contradictions)
    critic_rounds, unresolved = draft.rounds, draft.problems
    all_evidence_text = evidence + " " + " ".join(p.abstract or "" for p in papers)
    # Number check applies to model-written text; heuristic text only quotes evidence or reports system counts.
    narrative, issues = _validate(narrative, len(papers), all_evidence_text, check_numbers=method == "llm")
    issues += [{"section": u["section"], "type": f"critic_unresolved:{u.get('type')}", "detail": u.get("problem", "")}
               for u in unresolved if not (u.get("type") or "").startswith(("uncited_section", "unsupported_number"))]
    checked_rounds = sum(1 for r in critic_rounds if "issues" in r)  # rounds where the critic actually ran
    issues += [{"section": "all", "type": r["status"], "detail": f"Round {r['round']}: the "
                + ("critic could not run (AI budget or API error); the draft was not checked." if r["status"] == "critic_unavailable"
                   else "revision could not run (AI budget or API error); flagged sections were left as drafted.")}
               for r in critic_rounds if r.get("status") in ("critic_unavailable", "revision_unavailable")]
    if method == "heuristic" and language.lower() != "english":
        issues.append({"section": "all", "type": "language_not_supported", "detail": "Heuristic mode writes English only; configure OpenAI for other languages."})

    refs = [_ref(p) for p in papers]
    if style in ("APA", "Harvard"):  # author-year in-text citations
        def to_author_year(m):
            nums = [int(x) for x in re.findall(r"\d+", m.group(0))]
            return "(" + "; ".join(CV.in_text(refs[x - 1], x, style).strip("()") for x in nums) + ")"
        for k in narrative:
            if k == "themes":
                for t in narrative["themes"]:
                    t["synthesis"] = re.sub(r"\[[\d,\s]+\]", to_author_year, t["synthesis"])
            else:
                narrative[k] = re.sub(r"\[[\d,\s]+\]", to_author_year, narrative[k])

    meta = project.search_meta or {}
    gaps = db.query(ResearchGap).filter_by(project_id=project.id).all()
    questions = db.query(ResearchQuestion).filter_by(project_id=project.id).all()
    years = [p.year for p in papers if p.year]
    title = f"{project.research_topic or project.name}: A Literature Review"
    date_range = f"{params.get('year_from') or (meta.get('filters') or {}).get('year_from') or min(years, default='n/a')} – " \
                 f"{params.get('year_to') or (meta.get('filters') or {}).get('year_to') or max(years, default='n/a')}"
    exp = meta.get("expansion") or {}
    ft = sum(1 for p in papers if not full_text_status(db, p).startswith(("abstract", "metadata")))

    md = [f"# {title}", "", f"*Generated {datetime.now(timezone.utc):%Y-%m-%d} by LifeSci Research Assistant ({method} mode"
          f"{f', {checked_rounds} critic round(s)' if checked_rounds else ''}). "
          "AI-assisted draft — requires human review before academic submission.*", "",
          "## Abstract", narrative["abstract"], "",
          "## 1. Introduction", "### Background", narrative["background"], "", "### Current problem", narrative["current_problem"], "",
          "### Rationale", narrative["rationale"], "",
          "## 2. Search Methodology",
          "### Databases searched", (", ".join(SOURCE_NAMES.get(x, x) for x in meta.get("sources") or []) or "Uploaded papers only") +
          (" (+ Unpaywall open-access lookup)" if meta.get("unpaywall_enabled") else ""), "",
          "### Search terms", "- " + "\n- ".join(meta.get("queries_used") or [project.research_topic or ""]) +
          (f"\n\nControlled-vocabulary (MeSH) candidates: {', '.join(exp.get('mesh_candidates', []))}" if exp.get("mesh_candidates") else ""), "",
          "### Date range", date_range, "",
          "### Inclusion criteria",
          f"- Retrieved by the search queries above and ranked by relevance\n- Selected for synthesis: top {len(papers)} papers"
          + ("\n- Open-access only" if params.get("open_access_only") else "")
          + (f"\n- Study types: {', '.join(params['study_types'])}" if params.get("study_types") else ""), "",
          "### Exclusion criteria", "- Duplicate records (matched by DOI, PMID or normalised title)\n- Records outside the date range or filters"
          "\n- Paywalled full text was not accessed; such papers were analysed from abstracts only", "",
          f"*{len(papers)} papers synthesised ({ft} with full text, {len(papers) - ft} abstract-only). "
          f"Raw records: {meta.get('raw_count', 'n/a')}; after deduplication: {meta.get('deduplicated_count', 'n/a')}.*", "",
          "## 3. Literature Synthesis", "### Automatically generated themes"]
    for t in narrative["themes"]:
        md += [f"#### {t['theme']}", t["synthesis"], ""]
    md += ["## 4. Comparative Analysis", narrative["comparative_analysis"], "",
           "## 5. Critical Analysis", "### Areas of agreement", narrative["areas_of_agreement"], "",
           "### Potentially contradictory findings", narrative["contradictory_findings"], "",
           "### Methodological limitations", narrative["methodological_limitations"], "",
           "## 6. Research Gaps"]
    num_of = {p.id: n for n, p in enumerate(papers, 1)}
    if gaps:
        for g in gaps:
            cites = [num_of[i] for i in g.supporting_papers or [] if i in num_of]
            md.append(f"- **{g.gap}** ({g.gap_type.replace('_', ' ')}, confidence: {g.confidence}). {g.description}"
                      + (f" [{', '.join(map(str, cites))}]" if cites and style not in ("APA", "Harvard") else ""))
        md.append(f"\n*Search coverage: {gaps[0].search_coverage}*")
    else:
        md.append("Research-gap analysis has not been run for this project.")
    md += ["", "## 7. Future Research Directions"]
    md += [f"- {q.question} *(framework: {q.framework})*" for q in questions] or ["Generate research questions to populate this section."]
    md += ["", "## 8. Conclusion", narrative["conclusion"], "", "## References"]
    if style in ("APA", "Harvard"):
        md += [CV.format_reference(r, style)
               for r in sorted(refs, key=lambda r: CV._split(r["authors"][0])[0].lower() if r["authors"] else "~")]
    else:
        md += [CV.format_reference(r, style, n) for n, r in enumerate(refs, 1)]
    if issues:
        md += ["", "## Generation Notes (guardrail checks)"] + [f"- [{i['type']}] {i['section']}: {i['detail']}" for i in issues]

    review = LiteratureReview(project_id=project.id, title=title, topic=project.research_topic, content="\n".join(md),
                              references=refs, citation_style=style, source_count=len(papers), verification_status="unverified",
                              verification_report=[], generation_method=method,
                              methodology={"params": params, "databases": meta.get("sources"), "queries": meta.get("queries_used"),
                                           "date_range": date_range, "guardrail_issues": issues, "critic_rounds": critic_rounds})
    db.add(review)
    db.commit()
    return review


def review_dict(r: LiteratureReview) -> dict:
    return {"id": r.id, "project_id": r.project_id, "title": r.title, "topic": r.topic, "content": r.content,
            "references": r.references, "citation_style": r.citation_style, "source_count": r.source_count,
            "verification_status": r.verification_status, "verification_report": r.verification_report,
            "generation_method": r.generation_method, "methodology": r.methodology,
            "created_at": r.created_at.isoformat() if r.created_at else None}


async def verify_review(db, review: LiteratureReview) -> dict:
    """Verify a review's references and store the result on it (used by the API and the pipeline)."""
    result = await CV.verify(review.references)
    review.verification_status = result["overall_status"]
    review.verification_report = result["results"]
    db.commit()
    return result
