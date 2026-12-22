"""Full research pipeline as a Microsoft Agent Framework workflow graph:

    search -> evidence -> gaps -> questions -> review -> verify

Each step wraps an existing service function unchanged (their heuristic fallbacks still apply); the review step runs the
writer-critic workflow. A run executes in its own thread with its own event loop so the synchronous steps never block
the API, and its progress is written to `pipeline_runs` after every step for the UI to poll.
"""
import asyncio
import inspect
import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timezone

from agent_framework import Executor, WorkflowBuilder, WorkflowContext, handler

from backend.models.database import LiteratureReview, PipelineRun, Project, SessionLocal
from backend.security.audit import audit
from backend.services import evidence_engine, gap_engine, literature_review, search_service

log = logging.getLogger(__name__)
STEPS = ["search", "evidence", "gaps", "questions", "review", "verify"]


class PipelineBusy(Exception):
    pass


@dataclass
class RunState:
    run_id: str
    project_id: str
    params: dict


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _update(run_id: str, step: str | None = None, **fields) -> None:
    """Short-lived session per write: SQLite is shared with live API requests."""
    with SessionLocal() as db:
        run = db.get(PipelineRun, run_id)
        if run is None:
            return
        if step:
            steps = [dict(s) for s in run.steps or []]
            for s in steps:
                if s["name"] == step:
                    s.update({k: v for k, v in fields.items() if k in ("status", "summary", "error", "started_at", "finished_at")})
            run.steps = steps
            fields = {k: v for k, v in fields.items() if k == "current_step"}
        for k, v in fields.items():
            setattr(run, k, v)
        db.commit()


# --- steps: each opens its own session, takes ids, returns a one-line summary --------------------------------------

async def _search(s: RunState) -> str:
    with SessionLocal() as db:
        p = db.get(Project, s.project_id)
        if not p.research_topic:
            raise ValueError("The project has no research topic")
        filters = {k: s.params[k] for k in ("year_from", "year_to") if s.params.get(k)}
        out = await search_service.run_search(db, p, p.research_topic, s.params.get("sources"), filters)
        return f"{out['meta']['after_filters']} papers kept from {out['meta']['raw_count']} records"


async def _evidence(s: RunState) -> str:
    with SessionLocal() as db:
        out = await evidence_engine.build_matrix(db, db.get(Project, s.project_id))
        st = out["stats"]
        return f"{st['papers']} papers analysed, {st['full_text_fetched']} open-access full texts, {len(out['contradictions'])} potential contradictions"


def _gaps(s: RunState) -> str:
    with SessionLocal() as db:
        out = gap_engine.identify_gaps(db, db.get(Project, s.project_id))
        return f"{len(out['gaps'])} potential gaps ({out['method']})"


def _questions(s: RunState) -> str:
    with SessionLocal() as db:
        qs = gap_engine.generate_questions(db, db.get(Project, s.project_id), s.params.get("framework") or "PICO")
        return f"{len(qs)} research questions ({s.params.get('framework') or 'PICO'})"


def _review(s: RunState) -> str:
    # Runs in a worker thread: generate() starts its own event loop for the writer-critic workflow
    keys = ("year_from", "year_to", "desired_length", "citation_style", "language")
    with SessionLocal() as db:
        r = literature_review.generate(db, db.get(Project, s.project_id), {k: s.params[k] for k in keys if s.params.get(k)})
        _update(s.run_id, review_id=r.id)
        rounds = (r.methodology or {}).get("critic_rounds") or []
        checked = sum(1 for x in rounds if "issues" in x)
        critic = (f"{checked} critic round(s), {rounds[-1].get('issues', 0)} issue(s) left" if checked
                  else "critic did not run" if rounds else "no critic (heuristic)")
        return f"{r.source_count} references, {r.generation_method} mode, {critic}"


async def _verify(s: RunState) -> str:
    with SessionLocal() as db:
        review = db.get(LiteratureReview, db.get(PipelineRun, s.run_id).review_id)
        out = await literature_review.verify_review(db, review)
        return f"{out['counts']['verified']}/{sum(out['counts'].values())} references verified ({out['overall_status']})"


STEP_FUNCS = {"search": _search, "evidence": _evidence, "gaps": _gaps, "questions": _questions,
              "review": _review, "verify": _verify}


class Step(Executor):
    def __init__(self, name: str, last: bool):
        super().__init__(id=name)
        self.name, self.last = name, last

    @handler
    async def run(self, s: RunState, ctx: WorkflowContext[RunState, RunState]) -> None:
        _update(s.run_id, self.name, status="running", started_at=_now().isoformat(), current_step=self.name)
        fn = STEP_FUNCS[self.name]
        try:
            summary = await fn(s) if inspect.iscoroutinefunction(fn) else await asyncio.to_thread(fn, s)
        except Exception as e:
            _update(s.run_id, self.name, status="failed", error=f"{type(e).__name__}: {e}"[:500], finished_at=_now().isoformat())
            raise
        _update(s.run_id, self.name, status="done", summary=summary, finished_at=_now().isoformat())
        if self.last:
            await ctx.yield_output(s)
        else:
            await ctx.send_message(s)


def build_workflow():
    steps = [Step(n, last=i == len(STEPS) - 1) for i, n in enumerate(STEPS)]
    builder = WorkflowBuilder(name="research_pipeline", start_executor=steps[0])
    for a, b in zip(steps, steps[1:]):
        builder.add_edge(a, b)
    return builder.build()


def execute(run_id: str) -> None:
    """Thread entry point. Never raises: a bare thread would swallow the exception, so failures go to the run row."""
    with SessionLocal() as db:
        run = db.get(PipelineRun, run_id)
        state = RunState(run.id, run.project_id, dict(run.params or {}))
    try:
        asyncio.run(build_workflow().run(state))
        _update(run_id, status="completed", current_step=None, finished_at=_now())
        audit("pipeline_completed", state.project_id, run_id=run_id)
    except Exception as e:  # noqa: BLE001
        log.exception("Pipeline %s failed", run_id)
        _update(run_id, status="failed", error=f"{type(e).__name__}: {e}"[:500], finished_at=_now())
        audit("pipeline_failed", state.project_id, run_id=run_id, error=type(e).__name__)


def start(project_id: str, params: dict) -> PipelineRun:
    with SessionLocal() as db:
        if db.query(PipelineRun).filter_by(project_id=project_id, status="running").first():
            raise PipelineBusy("A pipeline run is already in progress for this project")
        run = PipelineRun(project_id=project_id, params=params, status="running",
                          steps=[{"name": n, "status": "pending"} for n in STEPS])
        db.add(run)
        db.commit()
    audit("pipeline_started", project_id, run_id=run.id)
    _spawn(run.id)
    return run


def _spawn(run_id: str) -> None:
    threading.Thread(target=execute, args=(run_id,), name=f"pipeline-{run_id[:8]}", daemon=True).start()


def mark_interrupted() -> None:
    """On startup: runs left 'running' by a restart can never finish (no resume), and would block their project."""
    with SessionLocal() as db:
        for run in db.query(PipelineRun).filter_by(status="running").all():
            run.status, run.error, run.finished_at = "interrupted", "Backend restarted during the run", _now()
        db.commit()


def run_dict(run: PipelineRun) -> dict:
    return {"id": run.id, "project_id": run.project_id, "status": run.status, "current_step": run.current_step,
            "steps": run.steps, "params": run.params,
            "review_id": run.review_id, "error": run.error,
            "created_at": run.created_at.isoformat() if run.created_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None}
