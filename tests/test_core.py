"""Offline unit tests for core logic (no network, no OpenAI). Run: python -m pytest tests -q"""
import numpy as np
import pytest
from fastapi import HTTPException

from backend.connectors.base import PaperRecord, clean_doi, strip_tags
from backend.security.files import paper_path
from backend.services import citation_verifier as CV
from backend.services.evidence_engine import _kmeans, direction_of_effect
from backend.services.literature_review import _validate
from backend.services.search_service import apply_filters, dedupe
from backend.services.usage import estimate_cost
from backend.utils import text as T


def test_dedupe_merges_by_doi_pmid_and_title():
    recs = [
        PaperRecord(title="PLGA nanoparticles for tumour targeting in mice", source="PubMed", doi="10.1/abc", pmid="1"),
        PaperRecord(title="PLGA nanoparticles for tumour targeting in mice", source="OpenAlex", doi="10.1/ABC".lower(),
                    abstract="longer abstract text", oa_status="open"),
        PaperRecord(title="PLGA Nanoparticles for Tumour Targeting in Mice.", source="DOAJ"),
        PaperRecord(title="A completely different paper about zebrafish", source="Crossref", pmid="2"),
    ]
    out = dedupe(recs)
    assert len(out) == 2
    merged = out[0]
    assert set(merged["sources"]) == {"PubMed", "OpenAlex", "DOAJ"}
    assert merged["abstract"] == "longer abstract text" and merged["oa_status"] == "open"


def test_filters():
    papers = [{"title": "a", "year": 2010, "sources": ["PubMed"], "oa_status": "open", "authors": ["Jane Doe"]},
              {"title": "b", "year": 2022, "sources": ["DOAJ"], "oa_status": "closed", "authors": ["John Roe"]}]
    assert [p["title"] for p in apply_filters(papers, {"year_from": 2015})] == ["b"]
    assert [p["title"] for p in apply_filters(papers, {"open_access_only": True})] == ["a"]
    assert [p["title"] for p in apply_filters(papers, {"author": "roe"})] == ["b"]
    assert [p["title"] for p in apply_filters(papers, {"source_database": ["pubmed"]})] == ["a"]


@pytest.mark.parametrize("text,expected", [
    ("Treatment significantly reduced tumour volume compared with saline.", "positive"),
    ("There was no significant difference in survival between groups.", "null"),
    ("The formulation increased toxicity and mortality in treated animals.", "negative"),
    ("Particles were characterised by DLS.", "unclear"),
])
def test_direction_of_effect(text, expected):
    assert direction_of_effect(text) == expected


@pytest.mark.parametrize("name,expected", [
    ("Jessica C. Hsu", ("Hsu", "JC")), ("Hsu JC", ("Hsu", "JC")), ("Hsu, Jessica C.", ("Hsu", "JC")),
    ("Van der Berg AB", ("Van der Berg", "AB")),
])
def test_name_parsing(name, expected):
    assert CV._split(name) == expected


def test_reference_styles():
    ref = {"title": "Nanoparticles in cancer", "authors": ["Jane A. Doe", "Rick Roe"], "journal": "J Nano", "year": 2020,
           "doi": "10.1/x", "pmid": "123"}
    assert CV.format_reference(ref, "Vancouver", 1) == "1. Doe JA, Roe R. Nanoparticles in cancer. J Nano. 2020. doi:10.1/x PMID: 123."
    assert CV.format_reference(ref, "APA").startswith("Doe, J. A., & Roe, R. (2020). Nanoparticles in cancer. J Nano.")
    assert CV.format_reference(ref, "IEEE", 2).startswith('[2] J. A. Doe, R. Roe, "Nanoparticles in cancer," J Nano, 2020.')
    assert CV.in_text(ref, 1, "Harvard") == "(Doe and Roe, 2020)"
    assert CV.in_text(ref, 1, "APA") == "(Doe & Roe, 2020)"
    assert CV.in_text({**ref, "authors": ["Anna Berg", "Carl Dahl", "Eva Frost"]}, 1, "APA") == "(Berg et al., 2020)"
    many = {**ref, "authors": [f"Author{i} X" for i in range(8)]}
    assert CV.format_reference(many, "AMA", 1).count(",") < CV.format_reference(many, "Vancouver", 1).count(",")


def test_duplicate_reference_detection():
    refs = [{"doi": "10.1/a", "title": "x"}, {"doi": "10.1/A", "title": "y"}, {"title": "Some sufficiently long unique title here"}]
    assert CV.find_duplicates(refs) == [(0, 1)]


def test_review_guardrails_remove_invalid_citations_and_flag_numbers():
    narrative = {k: "" for k in ("abstract", "background", "current_problem", "rationale", "comparative_analysis",
                                 "areas_of_agreement", "contradictory_findings", "methodological_limitations", "conclusion")}
    narrative["background"] = "Tumour growth fell by 87% [1] and survival improved [9]."
    narrative["conclusion"] = "Unsupported sweeping claim without citation."
    narrative["contradictory_findings"] = "No potentially contradictory findings were identified."
    narrative["themes"] = [{"theme": "T", "synthesis": "Uptake rose 45% [2, 7]."}]
    out, issues = _validate(narrative, n_refs=3, evidence_text="uptake rose 45% in cells", check_numbers=True)
    assert "[9]" not in out["background"] and "[1]" in out["background"]
    assert out["themes"][0]["synthesis"].endswith("[2].")
    types = {(i["section"], i["type"]) for i in issues}
    assert ("background", "invalid_citation_removed") in types
    assert ("background", "unsupported_number") in types      # 87 is not in the evidence
    assert ("theme:T", "unsupported_number") not in types     # 45 is in the evidence
    assert ("conclusion", "uncited_section") in types
    assert ("contradictory_findings", "uncited_section") not in types


def test_path_traversal_rejected():
    with pytest.raises(HTTPException):
        paper_path("../../etc", "abc")
    with pytest.raises(HTTPException):
        paper_path("proj", "..\\..\\evil")
    assert paper_path("proj1", "paper1").name == "paper1.pdf"


def test_kmeans_merges_singletons():
    rng = np.random.default_rng(0)
    a = rng.normal([1, 0, 0], 0.05, (6, 3))
    b = rng.normal([0, 1, 0], 0.05, (6, 3))
    outlier = np.array([[0, 0, 1.0]])
    x = np.vstack([a, b, outlier])
    x /= np.linalg.norm(x, axis=1, keepdims=True)
    labels = _kmeans(x, 3)
    assert min(np.bincount(labels)[np.bincount(labels) > 0]) >= 2


def test_text_helpers():
    assert clean_doi("https://doi.org/10.1000/ABC") == "10.1000/abc"
    assert strip_tags("<i>In vivo</i> &ndash; study") == "In vivo – study"
    assert T.find_terms("Samples from Children's Hospital of Philadelphia", ["children"]) == []
    assert T.find_terms("children aged 5-10", ["children"]) == ["children"]
    sent, score = T.best_supporting_sentence("tumour volume reduced", "Mice were used. Tumour volume was reduced by half.")
    assert sent.startswith("Tumour volume") and score > 0


def test_cost_estimate_uses_cached_rate():
    full = estimate_cost("gpt-4.1-mini", 1_000_000, 0, 0)
    cached = estimate_cost("gpt-4.1-mini", 1_000_000, 1_000_000, 0)
    assert cached < full
    assert estimate_cost("unknown-model", 1000, 0, 1000) == 0.0


def test_writer_critic_workflow_revises_only_flagged_sections(monkeypatch):
    import asyncio

    from backend.orchestration import review_loop as R
    from backend.services import literature_review as L
    narrative = {k: "Evidence is limited [1]." for k in L.NARRATIVE_KEYS if k != "themes"}
    narrative["conclusion"] = "The polymer cures diabetes [1]."
    narrative["themes"] = [{"theme": "T", "synthesis": "Uptake rose [2]."}]
    calls = []

    async def fake_run_json(operation, agent, system, user, *a, **k):
        calls.append(operation)
        if operation == "literature_review_generation":
            return narrative
        if operation == "literature_review_critique":
            first = calls.count("literature_review_critique") == 1
            return {"issues": [{"section": "conclusion", "type": "overstated", "problem": "Causal claim", "fix": "Hedge"}]
                    if first else []}
        assert '"conclusion"' in user and '"background"' not in user  # only flagged sections are sent
        return {"conclusion": "The polymer may lower glucose in the searched literature [1].", "background": "ignored"}

    monkeypatch.setattr(R, "run_json", fake_run_json)
    d = asyncio.run(R.run(R.ReviewTask("p", "t", "sys", "user", "evidence 1 2", n_refs=2, language="English")))
    assert calls == ["literature_review_generation", "literature_review_critique", "literature_review_revision",
                     "literature_review_critique"]
    assert d.narrative["conclusion"].startswith("The polymer may lower glucose")
    assert d.narrative["background"] == "Evidence is limited [1]."
    assert d.rounds[0]["revised_sections"] == ["conclusion"] and d.rounds[-1]["issues"] == 0 and d.problems == []


def test_writer_critic_workflow_stops_at_round_cap_and_reports_unresolved(monkeypatch):
    import asyncio

    from backend.orchestration import review_loop as R
    from backend.services import literature_review as L
    narrative = {k: "Evidence is limited [1]." for k in L.NARRATIVE_KEYS if k != "themes"}
    narrative["themes"] = [{"theme": "T", "synthesis": "Uptake rose [2]."}]
    calls = []

    async def fake_run_json(operation, *a, **k):
        calls.append(operation)
        if operation == "literature_review_generation":
            return narrative
        if operation == "literature_review_critique":
            return {"issues": [{"section": "background", "type": "unsupported", "problem": "p", "fix": "f"}]}
        return {"background": "Still evidence is limited [1]."}

    monkeypatch.setattr(R, "run_json", fake_run_json)
    d = asyncio.run(R.run(R.ReviewTask("p", "t", "sys", "user", "evidence 1 2", n_refs=2, language="English")))
    assert calls.count("literature_review_revision") == L.MAX_REVISIONS
    assert calls.count("literature_review_critique") == L.MAX_REVISIONS + 1
    assert d.problems and d.problems[0]["section"] == "background"


def test_writer_failure_yields_no_narrative(monkeypatch):
    import asyncio

    from backend.orchestration import review_loop as R

    async def fake_run_json(*a, **k):
        return None

    monkeypatch.setattr(R, "run_json", fake_run_json)
    d = asyncio.run(R.run(R.ReviewTask("p", "t", "sys", "user", "ev", n_refs=1, language="English")))
    assert d.narrative is None and d.rounds == []
