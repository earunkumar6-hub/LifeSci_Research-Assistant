import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, type Question } from "../api";
import { Empty, ErrorBox, MethodBadge, PageHeader, Spinner, useAction, useLoad } from "../components/ui";

const FRAMEWORKS = ["PICO", "PECO", "PICOT", "SPIDER", "Custom"];

export default function ResearchQuestions() {
  const { pid = "" } = useParams();
  const q = useLoad(() => api.get<Question[]>(`/api/projects/${pid}/research-questions`), [pid]);
  const [framework, setFramework] = useState("PICO");
  const act = useAction();

  async function generate() {
    const r = await act.run(() => api.post<Question[]>(`/api/projects/${pid}/research-questions`, { framework }));
    if (r) q.setData(r);
  }

  return (
    <div>
      <PageHeader title="Research Questions" subtitle="Generated from the potential research gaps, with rationale and supporting papers." />
      <ErrorBox error={act.error || q.error} />
      <div className="card mb-5 flex flex-wrap items-end gap-3">
        <div>
          <label className="label" htmlFor="fw">Framework</label>
          <select id="fw" className="input" value={framework} onChange={(e) => setFramework(e.target.value)}>
            {FRAMEWORKS.map((f) => <option key={f}>{f}</option>)}
          </select>
        </div>
        <button className="btn" onClick={generate} disabled={act.busy}>Generate questions</button>
        {act.busy && <Spinner label="Generating…" />}
      </div>
      {q.loading && !q.data ? <Spinner /> : !q.data?.length ? (
        <Empty>No research questions yet. <Link className="text-blue-700 underline" to={`/projects/${pid}/gaps`}>Identify research gaps</Link> first, then generate questions.</Empty>
      ) : (
        <div className="space-y-3">
          {q.data.map((x, i) => (
            <div key={x.id} className="card">
              <div className="mb-2 flex flex-wrap items-center gap-2">
                <span className="text-xs font-semibold text-gray-500">RQ{i + 1}</span>
                <span className="badge bg-blue-100 text-blue-800">{x.framework}</span>
                <MethodBadge method={x.generation_method} />
                <span className="badge bg-gray-100 text-gray-700">{x.status}</span>
              </div>
              <p className="font-medium">{x.research_question}</p>
              <dl className="mt-3 grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[11rem_1fr]">
                <dt className="text-gray-600">Gap addressed</dt><dd>{x.gap_addressed}</dd>
                <dt className="text-gray-600">Rationale</dt><dd>{x.rationale}</dd>
                <dt className="text-gray-600">Possible methodology</dt><dd>{x.possible_methodology}</dd>
                <dt className="text-gray-600">Expected contribution</dt><dd>{x.expected_contribution}</dd>
                <dt className="text-gray-600">Limitations</dt><dd>{x.limitations}</dd>
              </dl>
              {x.supporting_papers && x.supporting_papers.length > 0 && (
                <details className="mt-2 text-sm">
                  <summary className="cursor-pointer text-gray-700">Supporting papers ({x.supporting_papers.length})</summary>
                  <ul className="mt-1 space-y-1">
                    {x.supporting_papers.map((p) => <li key={p.id}><Link className="text-blue-800 hover:underline" to={`/projects/${pid}/papers/${p.id}`}>{p.title}</Link> <span className="text-xs text-gray-500">({p.year ?? "n.d."})</span></li>)}
                  </ul>
                </details>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
