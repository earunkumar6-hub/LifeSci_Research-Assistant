import { useMemo, useState } from "react";
import { api, download, type Project } from "../api";
import { ChartCard, Columns, HBars, Meter, compact, type Series } from "../components/charts";
import { ErrorBox, PageHeader, Spinner, useAction, useLoad } from "../components/ui";

interface Totals { key: string; input_tokens: number; cached_input_tokens: number; output_tokens: number; reasoning_tokens: number;
  total_tokens: number; estimated_cost_usd: number; requests: number; cached_token_percentage: number }
interface Summary extends Omit<Totals, "key"> { today_tokens: number; this_week_tokens: number; this_month_tokens: number;
  current_request_tokens: number; top_operation: string | null; failed_requests: number }
interface Budget { budget: Record<string, number>; month_cost_usd: number; monthly_remaining_usd: number; monthly_percent: number;
  today_tokens: number; daily_percent: number; projects: { project_id: string; cost_usd: number; percent: number }[];
  alerts: { type: string; message: string }[] }

const RANGES: [string, number | null][] = [["Today", 0], ["Last 7 days", 7], ["Last 30 days", 30], ["Last 90 days", 90], ["Month to date", -1], ["All time", null]];
const OPERATIONS = ["paper_metadata_extraction", "paper_analysis", "query_expansion", "literature_search_synthesis", "similarity_explanation",
  "evidence_extraction", "research_gap_analysis", "contradiction_analysis", "research_question_generation", "literature_review_generation",
  "citation_verification", "embedding"];
const TOKEN_SERIES: Series[] = [
  { key: "uncached", label: "Input (uncached)", color: "var(--series-1)" },
  { key: "cached", label: "Cached input", color: "var(--series-3)" },
  { key: "output", label: "Output", color: "var(--series-2)" },
];
const ALERT_ICON: Record<string, string> = { "100": "⛔", "80_": "⚠", unusually: "⚠", repeated: "⛔" };

function iso(d: Date) { return d.toISOString().slice(0, 10); }

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="card">
      <p className="text-xs text-gray-600">{label}</p>
      <p className={`mt-1 font-semibold ${/\d/.test(value) ? "text-2xl" : "text-base capitalize"}`}>{value}</p>
      {sub && <p className="text-xs text-gray-500">{sub}</p>}
    </div>
  );
}

export default function Usage() {
  const [range, setRange] = useState<number | null>(30);
  const [f, setF] = useState({ project_id: "", model: "", operation: "", provider: "" });
  const qs = useMemo(() => {
    const p = new URLSearchParams();
    const now = new Date();
    if (range === -1) p.set("start", iso(new Date(now.getFullYear(), now.getMonth(), 1)));
    else if (range !== null) p.set("start", iso(new Date(now.getTime() - range * 864e5)));
    Object.entries(f).forEach(([k, v]) => v && p.set(k, v));
    return p.toString();
  }, [range, f]);

  const projects = useLoad(() => api.get<Project[]>("/api/projects"), []);
  const summary = useLoad(() => api.get<Summary>(`/api/usage?${qs}`), [qs]);
  const daily = useLoad(() => api.get<Totals[]>(`/api/usage/daily?${qs}`), [qs]);
  const byOp = useLoad(() => api.get<Totals[]>(`/api/usage/by-operation?${qs}`), [qs]);
  const byModel = useLoad(() => api.get<Totals[]>(`/api/usage/by-model?${qs}`), [qs]);
  const budget = useLoad(() => api.get<Budget>("/api/usage/budget"), []);
  const [edit, setEdit] = useState<Record<string, string> | null>(null);
  const act = useAction();

  async function saveBudget() {
    const body = Object.fromEntries(Object.entries(edit ?? {}).map(([k, v]) => [k, Number(v)]));
    const r = await act.run(() => api.put<Budget>("/api/usage/budget", body));
    if (r) { budget.setData(r); setEdit(null); }
  }

  const s = summary.data, b = budget.data;
  const models = byModel.data?.map((m) => m.key) ?? [];
  const days = (daily.data ?? []).map((d) => ({ label: d.key.slice(5), date: d.key, total: d.total_tokens, cost: d.estimated_cost_usd,
    uncached: d.input_tokens - d.cached_input_tokens, cached: d.cached_input_tokens, output: d.output_tokens }));
  const empty = s && s.requests === 0;
  const dim = summary.loading && summary.data ? "opacity-60" : "";

  return (
    <div>
      <PageHeader title="AI Usage" subtitle="Actual token usage reported by the OpenAI API. All costs are estimates based on configured model pricing."
        actions={<>
          <button className="btn-secondary" onClick={() => act.run(() => download(`/api/usage/logs?format=csv&${qs}`, "ai_usage.csv"))}>Export CSV</button>
          <button className="btn-secondary" onClick={() => act.run(() => download(`/api/usage/logs?format=json&${qs}`, "ai_usage.json"))}>Export JSON</button>
        </>} />
      <ErrorBox error={act.error || summary.error || budget.error} />

      {/* One filter row above everything it scopes */}
      <div className="card mb-5 flex flex-wrap items-end gap-3">
        <div><label className="label">Date range</label>
          <select className="input" value={String(range)} onChange={(e) => setRange(e.target.value === "null" ? null : +e.target.value)}>
            {RANGES.map(([l, v]) => <option key={l} value={String(v)}>{l}</option>)}
          </select></div>
        <div><label className="label">Project</label>
          <select className="input" value={f.project_id} onChange={(e) => setF({ ...f, project_id: e.target.value })}>
            <option value="">All projects</option>
            {projects.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select></div>
        <div><label className="label">Model</label>
          <select className="input" value={f.model} onChange={(e) => setF({ ...f, model: e.target.value })}>
            <option value="">All models</option>{models.map((m) => <option key={m}>{m}</option>)}
          </select></div>
        <div><label className="label">Operation</label>
          <select className="input" value={f.operation} onChange={(e) => setF({ ...f, operation: e.target.value })}>
            <option value="">All operations</option>{OPERATIONS.map((o) => <option key={o} value={o}>{o.replace(/_/g, " ")}</option>)}
          </select></div>
        <div><label className="label">Provider</label>
          <select className="input" value={f.provider} onChange={(e) => setF({ ...f, provider: e.target.value })}>
            <option value="">All providers</option><option value="openai">OpenAI</option>
          </select></div>
      </div>

      {b && b.alerts.length > 0 && (
        <div className="mb-5 space-y-2">
          {b.alerts.map((a, i) => (
            <div key={i} role="alert" className={`rounded-lg border px-3 py-2 text-sm ${a.type.startsWith("100") || a.type.startsWith("repeated") ? "border-red-200 bg-red-50 text-red-800" : "border-amber-200 bg-amber-50 text-amber-900"}`}>
              <span aria-hidden className="mr-1">{Object.entries(ALERT_ICON).find(([k]) => a.type.startsWith(k))?.[1] ?? "⚠"}</span>
              <b>{a.type.replace(/_/g, " ")}:</b> {a.message}
            </div>
          ))}
        </div>
      )}

      {!s ? <Spinner label="Loading usage…" /> : (
        <div className={dim}>
          <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-7">
            <Tile label="Tokens used" value={compact(s.total_tokens)} sub={`${s.requests} requests`} />
            <Tile label="Estimated cost" value={`~${compact(s.estimated_cost_usd, true)}`} sub="estimate" />
            <Tile label="Remaining budget" value={b ? compact(b.monthly_remaining_usd, true) : "—"} sub="this month" />
            <Tile label="Input tokens" value={compact(s.input_tokens)} />
            <Tile label="Cached tokens" value={compact(s.cached_input_tokens)} sub={`${s.cached_token_percentage}% of input`} />
            <Tile label="Output tokens" value={compact(s.output_tokens)} sub={s.reasoning_tokens ? `${compact(s.reasoning_tokens)} reasoning` : undefined} />
            <Tile label="Top operation" value={s.top_operation ? s.top_operation.replace(/_/g, " ") : "—"} />
          </div>
          <p className="mb-5 text-xs text-gray-600">
            Today {compact(s.today_tokens)} · this week {compact(s.this_week_tokens)} · this month {compact(s.this_month_tokens)} tokens · last request {compact(s.current_request_tokens)} tokens
            {s.failed_requests > 0 && ` · ${s.failed_requests} failed/blocked requests`}
          </p>

          {b && (
            <div className="card mb-5 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold">Budget</h3>
                <button className="text-xs text-blue-700 hover:underline" onClick={() => setEdit(edit ? null : Object.fromEntries(Object.entries(b.budget).map(([k, v]) => [k, String(v)])))}>
                  {edit ? "Cancel" : "Edit limits"}
                </button>
              </div>
              <Meter percent={b.monthly_percent} label={`Monthly: ${compact(b.month_cost_usd, true)} of $${b.budget.monthly_budget_usd} (estimate)`} />
              <Meter percent={b.daily_percent} label={`Daily tokens: ${compact(b.today_tokens)} of ${compact(b.budget.daily_token_limit)}`} />
              {b.projects.map((p) => (
                <Meter key={p.project_id} percent={p.percent}
                  label={`Project ${projects.data?.find((x) => x.id === p.project_id)?.name ?? p.project_id.slice(0, 8)}: ${compact(p.cost_usd, true)} of $${b.budget.project_budget_usd}`} />
              ))}
              {edit && (
                <div className="grid gap-3 border-t border-black/10 pt-3 sm:grid-cols-3">
                  {Object.keys(edit).map((k) => (
                    <div key={k}><label className="label">{k.replace(/_/g, " ")}</label>
                      <input className="input" type="number" value={edit[k]} onChange={(e) => setEdit({ ...edit, [k]: e.target.value })} /></div>
                  ))}
                  <div className="sm:col-span-3"><button className="btn" onClick={saveBudget} disabled={act.busy}>Save budget</button></div>
                </div>
              )}
            </div>
          )}

          {empty ? (
            <div className="card text-sm text-gray-600">No AI requests recorded for this selection. Usage appears here once OpenAI is configured and AI features run.</div>
          ) : (
            <div className="grid gap-4 lg:grid-cols-2">
              <ChartCard title="Tokens by day" table={{ head: ["Date", "Tokens"], rows: days.map((d) => [d.date, d.total.toLocaleString()]) }}>
                <Columns data={days} series={[{ key: "total", label: "Tokens", color: "var(--series-1)" }]} />
              </ChartCard>
              <ChartCard title="Estimated cost by day" subtitle="USD, estimate" table={{ head: ["Date", "Cost (USD)"], rows: days.map((d) => [d.date, d.cost.toFixed(4)]) }}>
                <Columns data={days} series={[{ key: "cost", label: "Cost", color: "var(--series-1)" }]} format={(v) => compact(v, true)} />
              </ChartCard>
              <ChartCard title="Input vs output tokens" subtitle={`Cached share of input: ${s.cached_token_percentage}%`} legend={TOKEN_SERIES}
                table={{ head: ["Date", "Input (uncached)", "Cached input", "Output"], rows: days.map((d) => [d.date, d.uncached, d.cached, d.output]) }}>
                <Columns data={days} series={TOKEN_SERIES} />
              </ChartCard>
              <ChartCard title="Tokens by operation" table={{ head: ["Operation", "Tokens", "Requests", "Cost (USD)"], rows: (byOp.data ?? []).map((o) => [o.key, o.total_tokens, o.requests, o.estimated_cost_usd.toFixed(4)]) }}>
                <HBars color="var(--series-1)" data={(byOp.data ?? []).map((o) => ({ label: o.key.replace(/_/g, " "), value: o.total_tokens })).sort((a, z) => z.value - a.value)} />
              </ChartCard>
              <ChartCard title="Estimated cost by model" table={{ head: ["Model", "Cost (USD)", "Tokens"], rows: (byModel.data ?? []).map((m) => [m.key, m.estimated_cost_usd.toFixed(4), m.total_tokens]) }}>
                <HBars color="var(--series-1)" format={(v) => compact(v, true)} data={(byModel.data ?? []).map((m) => ({ label: m.key, value: m.estimated_cost_usd })).sort((a, z) => z.value - a.value)} />
              </ChartCard>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
