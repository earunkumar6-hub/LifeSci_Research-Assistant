"""Research Gap Agent: evidence coverage matrix -> candidate *potential* gaps with supporting papers and confidence."""
import re
from collections import Counter
from statistics import median

from backend.models.database import Contradiction, Paper, Project, ResearchGap, ResearchQuestion
from backend.services import llm
from backend.services.evidence_engine import select_papers
from backend.utils import text as T

GAP_TYPES = ["population_gap", "geographic_gap", "demographic_gap", "methodology_gap", "dataset_gap", "sample_size_gap",
             "outcome_gap", "intervention_gap", "comparison_gap", "replication_gap", "longitudinal_gap", "mechanistic_gap",
             "clinical_translation_gap", "contradictory_evidence", "understudied_theme"]
DESIGN_TIER = {"in vitro study": "preclinical", "in vivo study": "preclinical", "computational study": "preclinical",
               "randomized controlled trial": "clinical", "clinical trial": "clinical", "cohort study": "clinical",
               "case-control study": "clinical", "cross-sectional study": "clinical", "case report": "clinical"}


def _blob(p: Paper) -> str:
    a = p.analysis or {}
    return " ".join(filter(None, [p.title, p.abstract, *(str(a.get(f) or "") for f in ("population", "model_organism", "cell_line",
                                                                                       "methodology", "outcomes", "intervention", "dataset", "limitations"))]))


def coverage_matrix(papers: list[Paper]) -> dict:
    designs = Counter((p.analysis or {}).get("study_design") or T.study_design(p.abstract) or "unspecified" for p in papers)
    tiers = Counter(DESIGN_TIER.get(d, "other") for d in designs.elements())
    countries = Counter(c for p in papers for c in set(T.find_terms(" ".join(p.affiliations or []), T.COUNTRIES)))
    pops = Counter(t for p in papers for t in set(T.find_terms(_blob(p), T.POPULATION_TERMS)))
    organisms = Counter(t for p in papers for t in set(T.find_terms(_blob(p), T.ORGANISMS)))
    cells = Counter(m.group(0).upper() for p in papers for m in {m.group(0).lower(): m for m in T.CELL_LINE_RE.finditer(_blob(p))}.values())
    methods = Counter(t for p in papers for t in set(T.find_terms(_blob(p), T.METHOD_TERMS)))
    themes = Counter(p.theme or "General" for p in papers)
    sizes = []
    for p in papers:
        s = str((p.analysis or {}).get("sample_size") or "")
        if s.replace(",", "").isdigit():
            sizes.append(int(s.replace(",", "")))
    return {"papers": len(papers), "study_designs": dict(designs), "evidence_tiers": dict(tiers), "countries": dict(countries.most_common(15)),
            "populations": dict(pops), "organisms": dict(organisms), "cell_lines": dict(cells.most_common(10)),
            "methods": dict(methods.most_common(20)), "themes": dict(themes), "sample_sizes": sizes,
            "with_full_text": sum(1 for p in papers if p.full_text_path),
            "longitudinal": sum(1 for p in papers if re.search(r"long[- ]term|follow[- ]up|longitudinal|\d+[- ](months?|years?)", _blob(p), re.I)),
            "mechanistic": sum(1 for p in papers if re.search(r"mechanis|pathway|signal(l)?ing|molecular basis", _blob(p), re.I)),
            "comparative": sum(1 for p in papers if re.search(r"compared (with|to)|head[- ]to[- ]head|versus|\bvs\.?\b", _blob(p), re.I)),
            "datasets": sum(1 for p in papers if (p.analysis or {}).get("dataset"))}


def _fmt(counts: dict) -> str:
    return ", ".join(f"{k}: {v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1]))


def _ids(papers, pred) -> list[str]:
    return [p.id for p in papers if pred(p)][:12]


def _conf(n_support: int, total: int) -> str:
    if total >= 30 and n_support >= 8:
        return "high"
    if total >= 15 and n_support >= 4:
        return "medium"
    return "low"


def heuristic_gaps(papers: list[Paper], cov: dict, contradictions: list[Contradiction]) -> list[dict]:
    n = cov["papers"]
    gaps = []

    def add(gtype, gap, desc, support, evidence, area="", contradicting=None):
        gaps.append({"gap_type": gtype, "gap": gap, "description": desc, "supporting_papers": support,
                     "contradicting_papers": contradicting or [], "evidence": evidence, "research_area": area,
                     "confidence": _conf(len(support), n)})

    tiers = cov["evidence_tiers"]
    pre, clin = tiers.get("preclinical", 0), tiers.get("clinical", 0)
    if pre >= 3 and clin <= max(1, pre // 5):
        add("clinical_translation_gap", "Limited clinical evidence identified relative to preclinical studies",
            f"{pre} of {n} searched papers are preclinical (in vitro / in vivo / computational) versus {clin} clinical studies.",
            _ids(papers, lambda p: DESIGN_TIER.get((p.analysis or {}).get("study_design")) == "preclinical"),
            [f"Study design distribution: {_fmt(cov['study_designs'])}"], "Translation")
    humans = cov["populations"]
    if humans and len(humans) <= 2 and n >= 5:
        add("population_gap", "Potentially understudied populations in the searched literature",
            f"Only these population descriptors were identified: {', '.join(humans)}. Other groups appear rarely or not at all in the searched set.",
            _ids(papers, lambda p: bool(T.find_terms(_blob(p), T.POPULATION_TERMS))), [f"Population mentions: {_fmt(humans)}"], "Population")
    demo = {k: v for k, v in humans.items() if k in ("children", "pediatric", "paediatric", "elderly", "older adults", "women", "pregnant")}
    if clin >= 2 and sum(demo.values()) <= 1:
        add("demographic_gap", "Limited evidence identified for specific demographic groups (e.g. paediatric, elderly, pregnant)",
            "Clinical studies in the searched set rarely report subgroup populations.",
            _ids(papers, lambda p: DESIGN_TIER.get((p.analysis or {}).get("study_design")) == "clinical"), [f"Demographic mentions: {_fmt(demo) or 'none'}"], "Population")
    if cov["countries"]:
        total_c = sum(cov["countries"].values())
        top, top_n = max(cov["countries"].items(), key=lambda kv: kv[1])
        low_income = [c for c in cov["countries"] if c in ("Nigeria", "Kenya", "Ethiopia", "Bangladesh", "Pakistan", "Vietnam")]
        if top_n / total_c >= 0.4 or not low_income:
            add("geographic_gap", "Geographically concentrated evidence in the searched literature",
                f"Author affiliations are concentrated in {top} ({top_n}/{total_c} country mentions); low- and middle-income regions are rarely represented.",
                _ids(papers, lambda p: top in " ".join(p.affiliations or [])), [f"Affiliation countries: {_fmt(cov['countries'])}"], "Geography")
    orgs = cov["organisms"]
    if cov["cell_lines"] and len(cov["cell_lines"]) <= 3 and sum(cov["cell_lines"].values()) >= 3:
        add("population_gap", "Reliance on a small number of cell-line models",
            f"Cell-line experiments mostly use {', '.join(cov['cell_lines'])}; results may not generalise across tumour/tissue subtypes.",
            _ids(papers, lambda p: bool(T.CELL_LINE_RE.search(_blob(p)))), [f"Cell lines: {_fmt(cov['cell_lines'])}"], "Models")
    if orgs and set(orgs) <= {"mice", "mouse", "murine"} and sum(orgs.values()) >= 3:
        add("population_gap", "Animal evidence limited to rodent (murine) models",
            "In vivo studies identified use only mouse models; larger-animal models were not identified in the searched set.",
            _ids(papers, lambda p: bool(T.find_terms(_blob(p), ["mice", "mouse", "murine"]))), [f"Organisms: {_fmt(orgs)}"], "Models")
    if cov["methods"]:
        top_m, top_mn = max(cov["methods"].items(), key=lambda kv: kv[1])
        if top_mn >= max(3, n * 0.4) and len(cov["methods"]) <= 6:
            add("methodology_gap", "Methodological approaches appear concentrated",
                f"'{top_m}' dominates the reported methods ({top_mn}/{n} papers) with few alternative approaches identified.",
                _ids(papers, lambda p: top_m in _blob(p).lower()), [f"Methods: {_fmt(cov['methods'])}"], "Methodology")
    if cov["datasets"] <= max(1, n // 10):
        add("dataset_gap", "Few public or shared datasets identified",
            f"Only {cov['datasets']} of {n} papers reference an identifiable dataset, limiting reuse and meta-analysis.",
            _ids(papers, lambda p: bool((p.analysis or {}).get("dataset"))), [f"Papers with dataset mentions: {cov['datasets']}"], "Data")
    sizes = cov["sample_sizes"]
    if sizes and median(sizes) < 50:
        add("sample_size_gap", "Small sample sizes in the searched studies",
            f"Median reported sample size is {median(sizes)} across {len(sizes)} papers reporting one.",
            _ids(papers, lambda p: str((p.analysis or {}).get("sample_size") or "").isdigit()), [f"Sample sizes: {sorted(sizes)[:20]}"], "Methodology")
    if cov["longitudinal"] <= max(1, n // 8):
        add("longitudinal_gap", "Limited long-term / longitudinal evidence identified",
            f"Only {cov['longitudinal']} of {n} papers mention long-term follow-up or longitudinal assessment.",
            _ids(papers, lambda p: bool(re.search(r"long[- ]term|follow[- ]up|longitudinal", _blob(p), re.I))), [], "Outcomes")
    if cov["mechanistic"] <= max(1, n // 5):
        add("mechanistic_gap", "Mechanistic understanding appears limited in the searched literature",
            f"{cov['mechanistic']} of {n} papers report mechanistic or pathway-level investigation.",
            _ids(papers, lambda p: bool(re.search(r"mechanis|pathway", _blob(p), re.I))), [], "Mechanism")
    if cov["comparative"] <= max(1, n // 6):
        add("comparison_gap", "Few direct comparative (head-to-head) studies identified",
            f"{cov['comparative']} of {n} papers explicitly compare alternative interventions or formulations.",
            _ids(papers, lambda p: bool(re.search(r"compared (with|to)|head[- ]to[- ]head", _blob(p), re.I))), [], "Comparison")
    outcomes = Counter(w for p in papers for w in T.keywords((p.analysis or {}).get("outcomes") or "", 5))
    if outcomes and n >= 5 and len(outcomes) <= 5:
        add("outcome_gap", "Narrow range of reported outcomes",
            f"Outcomes cluster around: {', '.join(outcomes)}; patient-centred or safety/toxicity outcomes may be under-reported.",
            _ids(papers, lambda p: bool((p.analysis or {}).get("outcomes"))), [f"Outcome terms: {_fmt(outcomes)}"], "Outcomes")
    for theme, cnt in cov["themes"].items():
        if n >= 10 and cnt <= max(2, round(n * 0.12)):
            add("understudied_theme", f"Understudied area in the searched literature: {theme}",
                f"Only {cnt} of {n} analysed papers fall into this theme.", _ids(papers, lambda p, t=theme: p.theme == t),
                [f"Theme sizes: {_fmt(cov['themes'])}"], theme)
    primary = [p for p in papers if (p.analysis or {}).get("study_design") not in (None, "narrative review", "systematic review", "meta-analysis")]
    if len(primary) >= 3 and cov["study_designs"].get("randomized controlled trial", 0) + cov["study_designs"].get("clinical trial", 0) <= 1:
        add("replication_gap", "Limited independent replication of primary findings identified",
            f"{len(primary)} primary studies were identified, mostly single-centre preclinical designs; independent replication "
            "of the same formulation/intervention was not evident in the searched set.",
            [p.id for p in primary][:12], [f"Primary study designs: {_fmt(Counter((p.analysis or {}).get('study_design') or 'unspecified' for p in primary))}"], "Replication")
    for c in contradictions:
        if c.classification == "potential_contradiction":
            add("contradictory_evidence", f"Potentially conflicting findings: {c.topic}", c.explanation or "",
                [c.paper_a_id], [f"A: {c.finding_a[:200]}", f"B: {c.finding_b[:200]}"], c.topic, contradicting=[c.paper_b_id])
    interventions = Counter(w for p in papers for w in T.keywords((p.analysis or {}).get("intervention") or "", 3))
    if interventions and n >= 6 and max(interventions.values()) >= n * 0.4:
        top_i = max(interventions, key=interventions.get)
        add("intervention_gap", "Intervention space appears concentrated",
            f"Interventions frequently involve '{top_i}' ({interventions[top_i]} papers); alternatives were rarely identified.",
            _ids(papers, lambda p: top_i in ((p.analysis or {}).get("intervention") or "").lower()), [], "Intervention")
    return gaps


GAP_SYSTEM = """You are a research-gap analyst for life-science literature.
You receive an evidence coverage summary, compact paper evidence (IDs in brackets) and heuristic candidate gaps.
Refine and, if justified, add potential research gaps. Rules:
- Only use the evidence provided; cite supporting paper IDs exactly as given. Never invent papers.
- Use cautious wording: "potential research gap", "limited evidence identified", "understudied area in the searched literature".
- Never claim that no research exists.
- gap_type must be one of: """ + ", ".join(GAP_TYPES) + """.
Return JSON {"gaps": [{"gap": str, "gap_type": str, "description": str, "evidence": [str], "supporting_papers": [id],
"contradicting_papers": [id], "research_area": str, "confidence": "low|medium|high"}]} with at most 10 gaps."""


def identify_gaps(db, project: Project, paper_ids: list[str] | None = None) -> dict:
    papers = select_papers(db, project, paper_ids)
    analysed = [p for p in papers if (p.analysis or {}).get("extraction_method")]
    if not analysed:
        raise ValueError("Build the evidence matrix first so papers have extracted evidence.")
    cov = coverage_matrix(analysed)
    contradictions = db.query(Contradiction).filter_by(project_id=project.id).all()
    gaps = heuristic_gaps(analysed, cov, contradictions)
    method = "heuristic"
    valid_ids = {p.id for p in analysed}
    short = {p.id[:8]: p.id for p in analysed}
    compact = "\n".join(f"[{p.id[:8]}] {p.year} | {(p.analysis or {}).get('study_design')} | {p.theme} | "
                        f"{((p.analysis or {}).get('key_findings') or '')[:200]} | lim: {((p.analysis or {}).get('limitations') or '')[:120]}"
                        for p in analysed)
    ai = llm.llm_json("research_gap_analysis", "Research Gap Agent", GAP_SYSTEM,
                      f"COVERAGE: {cov}\n\nPAPERS:\n{compact}\n\nHEURISTIC CANDIDATES:\n" +
                      "\n".join(f"- {g['gap_type']}: {g['gap']} ({g['description']})" for g in gaps),
                      project.id, complex_task=True, max_output_tokens=4000)
    if ai and ai.get("gaps"):
        refined = []
        for g in ai["gaps"]:
            sup = [short.get(str(i)[:8]) for i in g.get("supporting_papers") or []]
            sup = [s for s in sup if s in valid_ids]  # drop any ID the model invented
            if not sup or g.get("gap_type") not in GAP_TYPES:
                continue
            con = [s for s in (short.get(str(i)[:8]) for i in g.get("contradicting_papers") or []) if s in valid_ids]
            refined.append({**g, "supporting_papers": sup, "contradicting_papers": con,
                            "confidence": g.get("confidence") if g.get("confidence") in ("low", "medium", "high") else "low"})
        if refined:
            gaps, method = refined, "llm"

    meta = project.search_meta or {}
    coverage = (f"Based on {len(analysed)} analysed papers ({cov['with_full_text']} with full text) from "
                f"{', '.join(meta.get('sources', [])) or 'uploaded papers'}; queries: {'; '.join(meta.get('queries_used', [])) or 'n/a'}; "
                f"searched {str(meta.get('searched_at', 'n/a'))[:10]}.")
    limitations = ("Gaps reflect only the searched and analysed literature (mostly abstracts), not all published research. "
                   "Coverage is limited by source selection, query terms and date range. Verify before relying on these findings.")
    for old in db.query(ResearchGap).filter_by(project_id=project.id).all():
        db.delete(old)
    rows = []
    for g in gaps:
        row = ResearchGap(project_id=project.id, gap=g["gap"], gap_type=g["gap_type"], description=g.get("description"),
                          evidence=g.get("evidence") or [], supporting_papers=g.get("supporting_papers") or [],
                          contradicting_papers=g.get("contradicting_papers") or [], confidence=g.get("confidence", "low"),
                          research_area=g.get("research_area"), search_coverage=coverage, limitations=limitations)
        db.add(row)
        rows.append(row)
    db.commit()
    return {"method": method, "coverage_matrix": cov, "gaps": [gap_dict(db, r) for r in rows]}


def gap_dict(db, g: ResearchGap) -> dict:
    def refs(ids):
        return [{"id": p.id, "title": p.title, "year": p.year, "doi": p.doi} for p in db.query(Paper).filter(Paper.id.in_(ids or [])).all()]
    return {"id": g.id, "gap": g.gap, "gap_type": g.gap_type, "description": g.description, "evidence": g.evidence,
            "supporting_papers": refs(g.supporting_papers), "contradicting_papers": refs(g.contradicting_papers),
            "research_area": g.research_area, "confidence": g.confidence, "search_coverage": g.search_coverage, "limitations": g.limitations}


# ---------- research questions ----------

RQ_SYSTEM = """You generate research questions from evidence-supported potential research gaps in life science.
Use the requested framework ({framework}). Base each question only on the given gap and evidence; do not invent results.
Return JSON {{"questions": [{{"gap_index": int, "research_question": str, "framework_elements": {{}}, "rationale": str,
"possible_methodology": str, "expected_contribution": str, "limitations": str}}]}} — one question per gap."""

FRAMEWORK_TEMPLATES = {
    "PICO": "In {P}, does the use of {I}, compared with {C}, improve {O}?",
    "PECO": "In {P}, is exposure to {E} compared with {C} associated with {O}?",
    "PICOT": "In {P}, does the use of {I}, compared with {C}, improve {O} over {T}?",
    "SPIDER": "What are the experiences of {S} regarding {PI}, as explored through {D}, in terms of {E}?",
    "Custom": "How can the {gap} be addressed for {P}, and what is the effect on {O}?",
}


GAP_OUTCOMES = {
    "clinical_translation_gap": "clinical efficacy and safety outcomes",
    "population_gap": "efficacy across a broader range of populations and disease models",
    "demographic_gap": "efficacy and safety in under-represented demographic groups",
    "geographic_gap": "outcomes in under-represented geographic settings",
    "dataset_gap": "reproducible outcomes supported by openly shared data",
    "sample_size_gap": "adequately powered efficacy estimates",
    "longitudinal_gap": "long-term efficacy, safety and biodegradation outcomes",
    "mechanistic_gap": "mechanistic endpoints explaining the therapeutic effect",
    "comparison_gap": "comparative efficacy against alternative formulations",
    "replication_gap": "reproducibility of the originally reported effects",
    "outcome_gap": "patient-centred and safety outcomes",
    "methodology_gap": "outcomes assessed with complementary methods",
    "intervention_gap": "outcomes of alternative intervention designs",
}


def _population_phrase(papers: list[Paper], gap_type: str) -> str:
    """Readable population/model phrase from supporting papers (never raw keyword fragments)."""
    if gap_type in ("clinical_translation_gap", "demographic_gap"):
        return "patients with the target condition"
    blob = " ".join(_blob(p) for p in papers)
    if T.find_terms(blob, ["patients"]):
        return "patients with the target condition"
    if T.find_terms(blob, ["mice", "mouse", "murine", "rats", "rat"]):
        return "clinically relevant animal models (beyond standard murine models)" if gap_type == "population_gap" else "preclinical animal models"
    if T.CELL_LINE_RE.search(blob):
        return "a broader panel of cell-line and primary-cell models"
    return "the target population (to be specified)"


def _intervention_phrase(topic: str) -> str:
    t = re.sub(r"\s+for\s+.*$", "", topic.strip(), flags=re.I)  # "X for cancer therapy" -> "X"
    return _lower_first(t) if t else "the intervention of interest"


def _lower_first(t: str) -> str:
    """Lower-case the first letter for mid-sentence use, but keep acronyms ("PLGA ...") intact."""
    return t if len(t) > 1 and t[1].isupper() else t[:1].lower() + t[1:]


def generate_questions(db, project: Project, framework: str = "PICO", gap_ids: list[str] | None = None) -> list[dict]:
    q = db.query(ResearchGap).filter_by(project_id=project.id)
    gaps = q.filter(ResearchGap.id.in_(gap_ids)).all() if gap_ids else q.all()
    if not gaps:
        raise ValueError("Identify research gaps first.")
    ai = llm.llm_json("research_question_generation", "Research Gap Agent", RQ_SYSTEM.format(framework=framework),
                      f"TOPIC: {project.research_topic}\n" + "\n".join(
                          f"GAP {i}: [{g.gap_type}] {g.gap} — {g.description} | evidence: {'; '.join(g.evidence or [])[:300]}"
                          for i, g in enumerate(gaps)), project.id, complex_task=True, max_output_tokens=3500)
    ai_by_gap = {int(x.get("gap_index", -1)): x for x in (ai or {}).get("questions") or [] if str(x.get("gap_index", "")).lstrip("-").isdigit()}

    for old in db.query(ResearchQuestion).filter(ResearchQuestion.gap_id.in_([g.id for g in gaps])).all():
        db.delete(old)
    out = []
    for i, g in enumerate(gaps):
        support = db.query(Paper).filter(Paper.id.in_(g.supporting_papers or [])).all()
        topic = project.research_topic or "the studied condition"
        if i in ai_by_gap and ai_by_gap[i].get("research_question"):
            x = ai_by_gap[i]
            question, detail, method = x["research_question"], x, "llm"
        else:
            outcome = (f"outcomes in the understudied area of {g.research_area.lower()}" if g.gap_type == "understudied_theme" and g.research_area
                       else GAP_OUTCOMES.get(g.gap_type, "relevant efficacy and safety outcomes"))
            slots = {"P": _population_phrase(support, g.gap_type), "I": _intervention_phrase(topic),
                     "C": "standard or comparator approaches", "O": outcome, "T": "a clinically meaningful follow-up period",
                     "E": _intervention_phrase(topic), "S": "affected patients and practitioners", "PI": _lower_first(topic),
                     "D": "qualitative interviews or mixed methods", "gap": _lower_first(g.gap)}
            question = FRAMEWORK_TEMPLATES.get(framework, FRAMEWORK_TEMPLATES["Custom"]).format(**slots)
            detail = {"framework_elements": slots,
                      "rationale": f"Addresses the {g.gap_type.replace('_', ' ')}: {g.description}",
                      "possible_methodology": {"clinical_translation_gap": "Early-phase clinical study or well-designed translational animal study",
                                               "sample_size_gap": "Adequately powered study with a pre-registered sample size calculation",
                                               "longitudinal_gap": "Longitudinal cohort or extended follow-up study",
                                               "mechanistic_gap": "Mechanistic experiments (pathway inhibition, omics profiling)",
                                               "comparison_gap": "Head-to-head comparative study with matched conditions",
                                               "replication_gap": "Independent replication using the original protocol"}.get(g.gap_type, "Study design appropriate to the gap"),
                      "expected_contribution": "Would strengthen the evidence base where limited evidence was identified in the searched literature.",
                      "limitations": "Generated from the searched literature only; requires expert review and feasibility assessment."}
            method = "heuristic"
        row = ResearchQuestion(gap_id=g.id, project_id=project.id, question=question, framework=framework, status="draft",
                               supporting_evidence={
                                   "rationale": detail.get("rationale"), "gap_addressed": g.gap,
                                   "supporting_papers": [{"id": p.id, "title": p.title, "year": p.year} for p in support],
                                   "possible_methodology": detail.get("possible_methodology"),
                                   "expected_contribution": detail.get("expected_contribution"),
                                   "limitations": detail.get("limitations"), "framework_elements": detail.get("framework_elements"),
                                   "generation_method": method})
        db.add(row)
        out.append(row)
    db.commit()
    return [question_dict(r) for r in out]


def question_dict(r: ResearchQuestion) -> dict:
    return {"id": r.id, "gap_id": r.gap_id, "research_question": r.question, "framework": r.framework, "status": r.status,
            **(r.supporting_evidence or {})}
