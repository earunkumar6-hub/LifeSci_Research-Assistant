"""Literature-review writer-critic loop as a Microsoft Agent Framework workflow graph:

    Writer -> Critic <-> Reviser        (the Critic yields the final draft)

Each executor calls an AI agent through agents.run_json (budget-metered, never raises). Prompts, guardrail checks and
the round cap live in services/literature_review.py; this module only routes the draft between the agents.
The Critic sees the deterministic guardrail findings too, and the Reviser rewrites only the flagged sections.
"""
import json
from dataclasses import dataclass, field

from agent_framework import Executor, WorkflowBuilder, WorkflowContext, handler

from backend.orchestration.agents import run_json
from backend.services import literature_review as L

WRITER, CRITIC = "Literature Review Agent", "Review Critic Agent"


@dataclass
class ReviewTask:
    project_id: str
    topic: str
    system: str  # REVIEW_SYSTEM, already formatted with language and length
    user: str  # topic, themes, contradictions and numbered evidence
    evidence: str
    n_refs: int
    language: str


@dataclass
class Draft:
    task: ReviewTask
    narrative: dict | None = None  # None = no AI draft; the caller falls back to the heuristic narrative
    revisions: int = 0
    rounds: list[dict] = field(default_factory=list)
    problems: list[dict] = field(default_factory=list)  # left unresolved when the loop ends


class Writer(Executor):
    @handler
    async def write(self, task: ReviewTask, ctx: WorkflowContext[Draft, Draft]) -> None:
        ai = await run_json("literature_review_generation", WRITER, task.system, task.user, task.project_id,
                            complex_task=True, max_output_tokens=6000)
        if not (ai and ai.get("themes")):
            await ctx.yield_output(Draft(task))
            return
        await ctx.send_message(Draft(task, narrative=ai))


class Critic(Executor):
    @handler
    async def critique(self, d: Draft, ctx: WorkflowContext[Draft, Draft]) -> None:
        t = d.task
        d.narrative, checks = L._validate(d.narrative, t.n_refs, t.evidence, check_numbers=True)
        draft = L._flat(d.narrative)
        crit = await run_json("literature_review_critique", CRITIC, L.CRITIC_SYSTEM,
                              f"EVIDENCE:\n{t.evidence}\n\nDRAFT (section key -> text):\n{json.dumps(draft, ensure_ascii=False)}",
                              t.project_id, complex_task=True, max_output_tokens=2000)
        if crit is None:  # critic unavailable (budget/API) -> keep the draft as is
            d.rounds.append({"round": d.revisions + 1, "status": "critic_unavailable"})
            d.problems = []
            await ctx.yield_output(d)
            return
        problems = [i for i in crit.get("issues") or [] if isinstance(i, dict) and i.get("section") in draft]
        problems += [{"section": c["section"], "type": c["type"], "problem": c["detail"],
                      "fix": "Cite the supporting evidence numbers, use only numbers present in the evidence, or say evidence is limited."}
                     for c in checks if c["type"] in ("uncited_section", "unsupported_number") and c["section"] in draft]
        d.problems = problems
        d.rounds.append({"round": d.revisions + 1, "issues": len(problems)})
        if not problems or d.revisions >= L.MAX_REVISIONS:
            await ctx.yield_output(d)
        else:
            await ctx.send_message(d)


class Reviser(Executor):
    @handler
    async def revise(self, d: Draft, ctx: WorkflowContext[Draft, Draft]) -> None:
        t, draft = d.task, L._flat(d.narrative)
        keys = sorted({p["section"] for p in d.problems})
        revised = await run_json("literature_review_revision", WRITER, L.REVISION_SYSTEM.format(language=t.language),
                                 f"TOPIC: {t.topic}\n\nEVIDENCE:\n{t.evidence}\n\n"
                                 f"SECTIONS TO REVISE:\n{json.dumps({k: draft[k] for k in keys}, ensure_ascii=False)}\n\n"
                                 "PROBLEMS:\n" + "\n".join(f"- [{p['section']}] {p.get('type')}: {p.get('problem')} Fix: {p.get('fix')}"
                                                           for p in d.problems),
                                 t.project_id, complex_task=True, max_output_tokens=3000)
        revised = {k: v for k, v in (revised or {}).items() if k in keys and isinstance(v, str) and v.strip()}
        if not revised:
            d.rounds[-1]["status"] = "revision_unavailable"
            await ctx.yield_output(d)
            return
        d.narrative = L._apply(d.narrative, revised)
        d.rounds[-1]["revised_sections"] = sorted(revised)
        d.revisions += 1
        await ctx.send_message(d)


async def run(task: ReviewTask) -> Draft:
    writer, critic, reviser = Writer(id="writer"), Critic(id="critic"), Reviser(id="reviser")
    workflow = (WorkflowBuilder(name="literature_review", start_executor=writer)
                .add_edge(writer, critic).add_edge(critic, reviser).add_edge(reviser, critic).build())
    (draft,) = (await workflow.run(task)).get_outputs()
    return draft
