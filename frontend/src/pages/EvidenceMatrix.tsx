import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, download, type Matrix } from "../api";
import { Empty, ErrorBox, PageHeader, Spinner, useAction, useLoad } from "../components/ui";

const DEFAULT_COLS = ["paper", "year", "study_design", "population_or_model", "sample_size", "intervention_or_exposure",
  "methodology", "key_finding", "limitations", "theme", "full_text_status"];

function Cell({ v }: { v: unknown }) {
  const s = v == null || v === "" ? "—" : String(v);
  const [open, setOpen] = useState(false);
  if (s.length <= 140) return <span className={s === "—" ? "text-gray-400" : ""}>{s}</span>;
  return (
    <span>
      {open ? s : `${s.slice(0, 140)}…`}
      <button className="ml-1 text-blue-700" onClick={() => setOpen(!open)}>{open ? "less" : "more"}</button>
    </span>
  );
}

export default function EvidenceMatrix() {
  const { pid = "" } = useParams();
  const m = useLoad(() => api.get<Matrix>(`/api/projects/${pid}/evidence-matrix`), [pid]);
  const [limit, setLimit] = useState(30);
  const [force, setForce] = useState(false);
  const [cols, setCols] = useState<string[]>(DEFAULT_COLS);
  const [theme, setTheme] = useState("all");
  const [stats, setStats] = useState<Matrix["stats"]>();
  const act = useAction();

  async function build() {
    const r = await act.run(() => api.post<Matrix>(`/api/projects/${pid}/evidence-matrix`, { limit, force }));
    if (r) {
      m.setData(r);
      setStats(r.stats);
    }
  }

  const data = m.data;
  const rows = (data?.rows ?? []).filter((r) => theme === "all" || r.theme === theme);
  return (
    <div>
      <PageHeader title="Evidence Matrix"
        subtitle="Structured evidence per paper, auto-generated themes and potentially conflicting findings."
        actions={<button className="btn-secondary" disabled={!data?.rows.length}
          onClick={() => act.run(() => download(`/api/projects/${pid}/export?file=evidence_matrix.csv`, "evidence_matrix.csv"))}>Download CSV</button>} />
      <ErrorBox error={act.error || m.error} />
      <div className="card mb-5 flex flex-wrap items-end gap-3">
        <div>
          <label className="label" htmlFor="limit">Papers to include (top by relevance + all uploads)</label>
          <input id="limit" type="number" min={1} max={100} className="input w-28" value={limit} onChange={(e) => setLimit(+e.target.value)} />
        </div>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={force} onChange={(e) => setForce(e.target.checked)} />Re-extract already analyzed papers</label>
        <button className="btn" onClick={build} disabled={act.busy}>{data?.rows.length ? "Rebuild matrix" : "Build evidence matrix"}</button>
        {act.busy && <Spinner label="Fetching open-access full text, extracting evidence, clustering themes…" />}
      </div>
      {stats && (
        <p className="mb-3 text-sm text-gray-600">
          {stats.papers} papers · {stats.full_text_fetched} full texts fetched from PMC · extraction: {Object.entries(stats.extraction).map(([k, v]) => `${k} ${v}`).join(", ")}
        </p>
      )}
      {m.loading && !data ? <Spinner /> : !data?.rows.length ? (
        <Empty>No evidence yet. Run a literature search or upload papers, then build the matrix.</Empty>
      ) : (
        <>
          <div className="mb-4 flex flex-wrap gap-2">
            <button className={`badge ${theme === "all" ? "bg-blue-700 text-white" : "bg-gray-100 text-gray-700"}`} onClick={() => setTheme("all")}>All themes ({data.rows.length})</button>
            {data.themes.map((t) => (
              <button key={t.theme} className={`badge ${theme === t.theme ? "bg-blue-700 text-white" : "bg-sky-100 text-sky-900"}`} onClick={() => setTheme(t.theme)}>
                {t.theme} ({t.paper_ids.length})
              </button>
            ))}
          </div>
          <details className="mb-3">
            <summary className="cursor-pointer text-sm text-gray-700">Columns ({cols.length}/{data.columns.length})</summary>
            <div className="mt-2 flex flex-wrap gap-3">
              {data.columns.map((c) => (
                <label key={c} className="flex items-center gap-1 text-xs">
                  <input type="checkbox" checked={cols.includes(c)} onChange={() => setCols(cols.includes(c) ? cols.filter((x) => x !== c) : data.columns.filter((x) => x === c || cols.includes(x)))} />
                  {c.replace(/_/g, " ")}
                </label>
              ))}
            </div>
          </details>
          <div className="overflow-x-auto rounded-xl border border-black/10 bg-white">
            <table className="min-w-full text-left text-xs">
              <thead className="bg-gray-50">
                <tr>{cols.map((c) => <th key={c} className="whitespace-nowrap border-b border-black/10 px-3 py-2 font-semibold text-gray-700">{c.replace(/_/g, " ")}</th>)}</tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={String(r.paper_id)} className="align-top odd:bg-white even:bg-gray-50/50">
                    {cols.map((c) => (
                      <td key={c} className={`border-b border-black/5 px-3 py-2 ${c === "paper" ? "min-w-64" : c.includes("finding") || c === "methodology" || c === "limitations" ? "min-w-56" : ""}`}>
                        {c === "paper" ? <Link className="text-blue-800 hover:underline" to={`/projects/${pid}/papers/${r.paper_id}`}>{String(r.paper)}</Link> : <Cell v={r[c]} />}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <h2 className="mt-8 mb-2 text-lg font-semibold">Potentially conflicting findings</h2>
          <p className="mb-3 text-xs text-gray-600">Pairs are compared on population, study design, intervention, outcome and direction of effect before being classified; differing conclusions are not automatically treated as contradictions.</p>
          {data.contradictions.length === 0 ? <Empty>No potentially conflicting findings detected among the analysed papers.</Empty> : (
            <div className="space-y-3">
              {data.contradictions.map((c) => (
                <div key={c.id} className="card text-sm">
                  <div className="mb-2 flex flex-wrap items-center gap-2">
                    <span className={`badge ${c.classification === "potential_contradiction" ? "bg-red-100 text-red-800" : "bg-amber-100 text-amber-900"}`}>{c.classification.replace(/_/g, " ")}</span>
                    <span className="text-xs text-gray-500">theme: {c.theme}</span>
                  </div>
                  <div className="grid gap-3 md:grid-cols-2">
                    {[[c.paper_a, c.finding_a], [c.paper_b, c.finding_b]].map(([p, f], i) => (
                      <div key={i} className="rounded-lg bg-gray-50 p-2">
                        {p && typeof p === "object" && <Link className="font-medium text-blue-800 hover:underline" to={`/projects/${pid}/papers/${p.id}`}>{p.title}</Link>}
                        <p className="mt-1 text-xs text-gray-700">{String(f)}</p>
                      </div>
                    ))}
                  </div>
                  <p className="mt-2 text-gray-800">{c.explanation}</p>
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}
