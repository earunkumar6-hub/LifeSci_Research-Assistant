import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, SOURCES, type PipelineRun, type Project } from "../api";
import { ErrorBox, Notice, PageHeader, Spinner, useAction, useLoad } from "../components/ui";

const STEP_LABELS: Record<string, string> = {
  search: "Literature search",
  evidence: "Evidence matrix",
  gaps: "Research gaps",
  questions: "Research questions",
  review: "Literature review (writer + critic agents)",
  verify: "Citation verification",
};

const STEP_STYLE: Record<string, string> = {
  pending: "bg-gray-100 text-gray-600",
  running: "bg-blue-100 text-blue-800",
  done: "bg-green-100 text-green-800",
  failed: "bg-red-100 text-red-800",
};

export default function Pipeline() {
  const { pid = "" } = useParams();
  const project = useLoad(() => api.get<Project>(`/api/projects/${pid}`), [pid]);
  const latest = useLoad(() => api.get<PipelineRun | null>(`/api/projects/${pid}/pipeline`), [pid]);
  const [p, setP] = useState({ year_from: "", year_to: "", framework: "PICO", desired_length: "medium", citation_style: "Vancouver",
    sources: [] as string[] });
  const start = useAction();
  const run = latest.data;
  const running = run?.status === "running";

  // Poll while a run is in progress
  useEffect(() => {
    if (!running) return;
    const t = setInterval(latest.reload, 3000);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [running]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const body = {
      year_from: p.year_from ? +p.year_from : undefined, year_to: p.year_to ? +p.year_to : undefined,
      framework: p.framework, desired_length: p.desired_length, citation_style: p.citation_style,
      sources: p.sources.length ? p.sources : undefined,
    };
    const r = await start.run(() => api.post<PipelineRun>(`/api/projects/${pid}/pipeline`, body));
    if (r) latest.setData(r);
  }

  const toggle = (v: string) => setP((x) => ({ ...x, sources: x.sources.includes(v) ? x.sources.filter((s) => s !== v) : [...x.sources, v] }));

  return (
    <div className="max-w-3xl">
      <PageHeader title="Full Pipeline"
        subtitle="Runs search, evidence matrix, gaps, questions, literature review and citation verification in one go." />
      <ErrorBox error={start.error || latest.error || project.error} />
      <Notice tone="warn">
        A full run makes many AI calls (evidence extraction for about 30 papers, gap analysis, questions, and the review with up to
        2 critic rounds). Check your limits on the AI Usage page first. Each run replaces the project's research gaps and adds a
        new set of research questions.
      </Notice>

      <form className="card mb-6 space-y-4" onSubmit={submit}>
        <p className="text-sm">Topic: <span className="font-medium">{project.data?.research_topic || "—"}</span></p>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <div>
            <label className="label" htmlFor="pl-from">Year from</label>
            <input id="pl-from" className="input" type="number" value={p.year_from} onChange={(e) => setP({ ...p, year_from: e.target.value })} />
          </div>
          <div>
            <label className="label" htmlFor="pl-to">Year to</label>
            <input id="pl-to" className="input" type="number" value={p.year_to} onChange={(e) => setP({ ...p, year_to: e.target.value })} />
          </div>
          <div>
            <label className="label" htmlFor="pl-fw">Question framework</label>
            <select id="pl-fw" className="input" value={p.framework} onChange={(e) => setP({ ...p, framework: e.target.value })}>
              {["PICO", "PECO", "PICOT", "SPIDER", "Custom"].map((f) => <option key={f}>{f}</option>)}
            </select>
          </div>
          <div>
            <label className="label" htmlFor="pl-len">Review length</label>
            <select id="pl-len" className="input" value={p.desired_length} onChange={(e) => setP({ ...p, desired_length: e.target.value })}>
              <option value="short">Short (~800 words)</option><option value="medium">Medium (~1,500 words)</option><option value="long">Long (~2,500 words)</option>
            </select>
          </div>
          <div>
            <label className="label" htmlFor="pl-style">Citation style</label>
            <select id="pl-style" className="input" value={p.citation_style} onChange={(e) => setP({ ...p, citation_style: e.target.value })}>
              {["Vancouver", "APA", "Harvard", "AMA", "IEEE"].map((s) => <option key={s}>{s}</option>)}
            </select>
          </div>
        </div>
        <fieldset>
          <legend className="label">Sources (none selected = defaults)</legend>
          <div className="flex flex-wrap gap-3">
            {SOURCES.map((s) => (
              <label key={s.id} className="inline-flex items-center gap-1.5 text-sm">
                <input type="checkbox" checked={p.sources.includes(s.id)} onChange={() => toggle(s.id)} /> {s.label}
              </label>
            ))}
          </div>
        </fieldset>
        <button className="btn" disabled={start.busy || running || !project.data?.research_topic}>
          {running ? "Running…" : "Run full pipeline"}
        </button>
      </form>

      {run && (
        <div className="card">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <p className="text-sm font-medium">
              Last run: <span className="capitalize">{run.status}</span>
              {run.created_at && <span className="ml-2 text-xs text-gray-500">started {new Date(run.created_at).toLocaleString()}</span>}
            </p>
            {running && <Spinner label={`Running ${STEP_LABELS[run.current_step ?? ""] ?? ""}…`} />}
          </div>
          <ol className="space-y-2">
            {run.steps.map((s, i) => (
              <li key={s.name} className="flex flex-wrap items-start gap-2 text-sm">
                <span className="w-5 text-gray-500">{i + 1}.</span>
                <span className="min-w-48 font-medium">{STEP_LABELS[s.name] ?? s.name}</span>
                <span className={`badge ${STEP_STYLE[s.status] ?? STEP_STYLE.pending}`}>{s.status}</span>
                {s.summary && <span className="text-gray-600">{s.summary}</span>}
                {s.error && <span className="w-full pl-7 text-red-700">{s.error}</span>}
              </li>
            ))}
          </ol>
          {run.error && !run.steps.some((s) => s.error) && <p className="mt-3 text-sm text-red-700">{run.error}</p>}
          {run.status === "completed" && run.review_id && (
            <p className="mt-4 text-sm">
              <Link className="text-blue-700 underline" to={`/projects/${pid}/review`}>Open the literature review</Link>
              {" · "}
              <Link className="text-blue-700 underline" to={`/projects/${pid}/export`}>Export</Link>
            </p>
          )}
        </div>
      )}
    </div>
  );
}
