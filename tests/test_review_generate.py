"""Offline test of literature_review.generate() through the writer-critic workflow (in-memory database, stub AI)."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.models.database import Base, Paper, Project
from backend.orchestration import review_loop as R
from backend.services import literature_review as L


@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    p = Project(id="p1", name="P", research_topic="Polymer nanoparticles for insulin delivery")
    session.add(p)
    for i in range(3):
        session.add(Paper(id=f"x{i}", project_id="p1", title=f"Insulin-loaded polymer nanoparticles study {i}", year=2022 + i,
                          abstract="Nanoparticles lowered blood glucose by 40% in diabetic rats.", authors=["Doe J"],
                          relevance_score=0.9 - i / 10, origin="search", source="PubMed"))
    session.commit()
    yield session
    session.close()


def _narrative():
    n = {k: "Nanoparticles lowered blood glucose by 40% in diabetic rats [1, 2]." for k in L.NARRATIVE_KEYS if k != "themes"}
    n["themes"] = [{"theme": "General", "synthesis": "Glucose fell in rats [3]."}]
    return n


def test_generate_runs_writer_critic_workflow(db, monkeypatch):
    calls = []

    async def fake(operation, *a, **k):
        calls.append(operation)
        return _narrative() if operation == "literature_review_generation" else {"issues": []}

    monkeypatch.setattr(R, "run_json", fake)
    r = L.generate(db, db.get(Project, "p1"), {"desired_length": "short"})
    assert calls == ["literature_review_generation", "literature_review_critique"]
    assert r.generation_method == "llm" and r.source_count == 3 and len(r.references) == 3
    assert "(llm mode, 1 critic round(s))" in r.content
    assert r.methodology["critic_rounds"] == [{"round": 1, "issues": 0}]


def test_generate_reports_critic_that_could_not_run(db, monkeypatch):
    async def fake(operation, *a, **k):
        return _narrative() if operation == "literature_review_generation" else None

    monkeypatch.setattr(R, "run_json", fake)
    r = L.generate(db, db.get(Project, "p1"), {})
    assert r.generation_method == "llm"
    assert "critic round" not in r.content.split("\n")[2]  # header claims no critic rounds
    assert "critic_unavailable" in r.content and "the draft was not checked" in r.content


def test_generate_falls_back_to_heuristic_when_writer_unavailable(db, monkeypatch):
    async def fake(*a, **k):
        return None

    monkeypatch.setattr(R, "run_json", fake)
    r = L.generate(db, db.get(Project, "p1"), {})
    assert r.generation_method == "heuristic" and r.source_count == 3
