"""Regression: evidence extraction must not hold an SQLite write lock while the next AI call logs usage
through a separate connection (caused 'database is locked' from the second batch of 6 papers onward)."""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.models.database import AuditLog, Base, Paper, Project
from backend.services import evidence_engine as E


def test_multi_batch_extraction_lets_other_connections_write(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'lock.db'}", connect_args={"timeout": 0.5})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    db = Session()
    project = Project(id="p1", name="P", research_topic="t")
    papers = [Paper(id=f"x{i}", project_id="p1", title=f"Paper {i}", abstract="Glucose fell by 40% in treated rats.")
              for i in range(E.BATCH + 2)]  # two batches
    db.add_all([project, *papers])
    db.commit()

    def llm_json_logging_like_usage_record(*a, **k):
        with Session() as other:  # what usage.record does on every AI call
            other.add(AuditLog(action="ai_call"))
            other.commit()
        return None  # heuristic extraction

    monkeypatch.setattr(E.llm, "llm_json", llm_json_logging_like_usage_record)
    counts = E.extract_structured(db, project, papers)
    assert counts["heuristic"] == len(papers)
    with Session() as check:
        assert check.query(AuditLog).count() == 2
    db.close()
