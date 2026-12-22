import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, type Gap } from "../api";
import { ConfidenceBadge, Empty, ErrorBox, MethodBadge, Notice, PageHeader, Spinner, useAction, useLoad } from "../components/ui";

export default function ResearchGaps() {
  const { pid = "" } = useParams();
  const g = useLoad(() => api.get<{ gaps: Gap[] }>(`/api/projects/${pid}/research-gaps`), [pid]);
  const [method, setMethod] = useState<string>();
  const [type, setType] = useState("all");
  const act = useAction();

  async function run() {
    const r = await act.run(() => api.post<{ gaps: Gap[]; method: string }>(`/api/projects/${pid}/research-gaps`, {}));
    if (r) {
      g.setData({ gaps: r.gaps });
      setMethod(r.method);
    }
  }

  const gaps = g.data?.gaps ?? [];
  const types = [...new Set(gaps.map((x) => x.gap_type))];
  const shown = gaps.filter((x) => type === "all" || x.gap_type === type);
  const byConf = (c: string) => gaps.filter((x) => x.confidence === c).length;

  return (
    <div>
      <PageHeader title="Research Gap Dashboard" subtitle="Potential, evidence-supported gaps in the searched literature."
        actions={<><button className="btn" onClick={run} disabled={act.busy}>{gaps.length ? "Re-run gap analysis" : "Identify research gaps"}</button>
          <Link className="btn-secondary" to={`/projects/${pid}/questions`}>Research questions →</Link></>} />
      <Notice tone="warn">
        These are <b>potential</b> gaps based only on the papers retrieved and analysed in this project — not a claim that no research exists.
        Verify against the literature before relying on them.
      </Notice>
      <ErrorBox error={act.error || g.error} />
      {act.busy && <div className="mb-3"><Spinner label="Building coverage matrix and comparing study dimensions…" /></div>}
      {g.loading && !g.data ? <Spinner /> : gaps.length === 0 ? (
        <Empty>No gaps yet. Build the evidence matrix first, then identify research gaps.</Empty>
      ) : (
        <>
          <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-4">
            <div className="card"><p className="text-xs text-gray-600">Potential gaps</p><p className="text-2xl font-semibold">{gaps.length}</p></div>
            <div className="card"><p className="text-xs text-gray-600">High confidence</p><p className="text-2xl font-semibold">{byConf("high")}</p></div>
            <div className="card"><p className="text-xs text-gray-600">Medium confidence</p><p className="text-2xl font-semibold">{byConf("medium")}</p></div>
            <div className="card"><p className="text-xs text-gray-600">Low confidence</p><p className="text-2xl font-semibold">{byConf("low")}</p></div>
          </div>
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <select className="input max-w-64" value={type} onChange={(e) => setType(e.target.value)}>
              <option value="all">All gap types</option>
              {types.map((t) => <option key={t} value={t}>{t.replace(/_/g, " ")}</option>)}
            </select>
            <MethodBadge method={method} />
          </div>
          <div className="space-y-3">
            {shown.map((x) => (
              <div key={x.id} className="card">
                <div className="mb-1 flex flex-wrap items-center gap-2">
                  <span className="badge bg-sky-100 text-sky-900">{x.gap_type.replace(/_/g, " ")}</span>
                  <ConfidenceBadge value={x.confidence} />
                  {x.research_area && <span className="text-xs text-gray-500">{x.research_area}</span>}
                </div>
                <h3 className="font-medium">{x.gap}</h3>
                <p className="mt-1 text-sm text-gray-700">{x.description}</p>
                {x.evidence.length > 0 && <ul className="mt-2 list-disc pl-5 text-xs text-gray-600">{x.evidence.map((e, i) => <li key={i}>{e}</li>)}</ul>}
                <details className="mt-2 text-sm">
                  <summary className="cursor-pointer text-gray-700">Supporting papers ({x.supporting_papers.length}){x.contradicting_papers.length > 0 && ` · contradicting (${x.contradicting_papers.length})`}</summary>
                  <ul className="mt-2 space-y-1">
                    {x.supporting_papers.map((p) => <li key={p.id}><Link className="text-blue-800 hover:underline" to={`/projects/${pid}/papers/${p.id}`}>{p.title}</Link> <span className="text-xs text-gray-500">({p.year ?? "n.d."})</span></li>)}
                    {x.contradicting_papers.map((p) => <li key={p.id}><span className="badge mr-1 bg-red-100 text-red-800">contradicting</span><Link className="text-blue-800 hover:underline" to={`/projects/${pid}/papers/${p.id}`}>{p.title}</Link></li>)}
                  </ul>
                  <p className="mt-2 text-xs text-gray-500">Search coverage: {x.search_coverage}</p>
                  <p className="mt-1 text-xs text-gray-500">Limitations: {x.limitations}</p>
                </details>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
