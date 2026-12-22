"""Offline tests for the research pipeline workflow (stub steps, in-memory database)."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.models.database import Base, PipelineRun
from backend.orchestration import pipeline as P


@pytest.fixture
def pl(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(P, "SessionLocal", Session)
    monkeypatch.setattr(P, "audit", lambda *a, **k: None)
    monkeypatch.setattr(P, "_spawn", lambda run_id: None)  # tests call P.execute inline instead of in a thread
    ran = []

    def stub(name, fail=False, is_async=False):
        def sync_fn(s):
            ran.append(name)
            if fail:
                raise ValueError(f"{name} broke")
            return f"{name} ok"

        async def async_fn(s):
            return sync_fn(s)
        return async_fn if is_async else sync_fn

    def use(fail_at=None):
        monkeypatch.setattr(P, "STEP_FUNCS", {n: stub(n, n == fail_at, is_async=n in ("search", "verify")) for n in P.STEPS})

    def run(project_id="p1"):
        rid = P.start(project_id, {"framework": "PICO"}).id
        P.execute(rid)
        with Session() as db:
            return db.get(PipelineRun, rid)

    return type("PL", (), {"Session": Session, "ran": ran, "use": staticmethod(use), "run": staticmethod(run)})


def test_all_steps_run_in_order_and_run_completes(pl):
    pl.use()
    run = pl.run()
    assert pl.ran == P.STEPS
    assert run.status == "completed" and run.current_step is None and run.finished_at
    assert [(s["name"], s["status"], s["summary"]) for s in run.steps] == [(n, "done", f"{n} ok") for n in P.STEPS]


def test_failed_step_stops_the_run_and_is_recorded(pl):
    pl.use(fail_at="gaps")
    run = pl.run()
    assert pl.ran == ["search", "evidence", "gaps"]
    assert run.status == "failed" and "gaps broke" in run.error
    status = {s["name"]: s["status"] for s in run.steps}
    assert status["gaps"] == "failed" and status["questions"] == "pending" and status["evidence"] == "done"


def test_second_run_refused_while_one_is_running(pl):
    pl.use()
    P.start("p1", {})  # thread start is stubbed, so this run stays 'running'
    with pytest.raises(P.PipelineBusy):
        P.start("p1", {})
    P.start("p2", {})  # other projects are not blocked


def test_restart_marks_running_runs_interrupted(pl):
    run = P.start("p1", {})
    P.mark_interrupted()
    with pl.Session() as db:
        assert db.get(PipelineRun, run.id).status == "interrupted"
    P.start("p1", {})  # the project is no longer blocked
