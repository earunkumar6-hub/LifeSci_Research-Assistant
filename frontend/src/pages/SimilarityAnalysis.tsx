import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, type PaperProfile, type SimilarityResult } from "../api";
import { Empty, ErrorBox, Notice, PageHeader, Spinner, useAction, useLoad } from "../components/ui";

interface SimResponse { disclaimer: string; embedding_mode: string; scope: string; results: SimilarityResult[] }

export default function SimilarityAnalysis() {
  const { pid = "", paperId = "" } = useParams();
  const paper = useLoad(() => api.get<PaperProfile>(`/api/papers/${paperId}`), [paperId]);
  const [scope, setScope] = useState("project");
  const [res, setRes] = useState<SimResponse | null>(null);
  const { busy, error, run } = useAction();

  async function go() {
    const r = await run(() => api.post<SimResponse>(`/api/papers/${paperId}/similarity`, { scope, top_k: 15 }));
    if (r) setRes(r);
  }

  return (
    <div>
      <PageHeader title="Similarity Analysis"
        subtitle={paper.data ? <>Source paper: <Link className="text-blue-800 hover:underline" to={`/projects/${pid}/papers/${paperId}`}>{paper.data.title}</Link></> : undefined} />
      <Notice>
        Similarity scores measure semantic/content similarity (abstract, sections, research question, methodology, plus lexical overlap).
        They are <b>not</b> plagiarism percentages and say nothing about originality.
      </Notice>
      <ErrorBox error={error || paper.error} />
      <div className="card mb-5 flex flex-wrap items-end gap-3">
        <div>
          <label className="label" htmlFor="scope">Compare against</label>
          <select id="scope" className="input" value={scope} onChange={(e) => setScope(e.target.value)}>
            <option value="project">Papers in this project</option>
            <option value="all">All projects</option>
          </select>
        </div>
        <button className="btn" onClick={go} disabled={busy}>Find similar papers</button>
        {busy && <Spinner label="Embedding and comparing…" />}
        {res && <span className="text-xs text-gray-500">Embeddings: {res.embedding_mode}</span>}
      </div>
      {res && res.results.length === 0 && <Empty>No similar papers found. Run a literature search first so there is something to compare against.</Empty>}
      <div className="space-y-3">
        {res?.results.map((r) => (
          <div key={r.paper_id} className="card">
            <div className="flex items-start justify-between gap-3">
              <Link to={`/projects/${pid}/papers/${r.paper_id}`} className="font-medium text-blue-800 hover:underline">{r.title}</Link>
              <div className="shrink-0 text-right">
                <p className="text-lg font-semibold">{r.similarity_score.toFixed(2)}</p>
                <p className="text-xs text-gray-500">strongest: {r.similarity_type.replace(/_/g, " ")}</p>
              </div>
            </div>
            <p className="text-xs text-gray-600">{r.authors.slice(0, 3).join(", ")}{r.authors.length > 3 ? " et al." : ""} · {r.year ?? "n.d."} · {r.source}{r.doi ? ` · DOI ${r.doi}` : ""}</p>
            <div className="mt-2 grid gap-1 text-xs text-gray-700 sm:grid-cols-2">
              <p><b>Component scores:</b> {Object.entries(r.component_scores).map(([k, v]) => `${k.replace(/_/g, " ")} ${v.toFixed(2)}`).join(" · ")}</p>
              {r.matched_sections.length > 0 && <p><b>Matched sections:</b> {r.matched_sections.join(", ")}</p>}
              {r.shared_topics.length > 0 && <p><b>Shared topics:</b> {r.shared_topics.join(", ")}</p>}
              {r.shared_methods.length > 0 && <p><b>Shared methods:</b> {r.shared_methods.join(", ")}</p>}
              {r.shared_population_or_model.length > 0 && <p><b>Shared population/model:</b> {r.shared_population_or_model.join(", ")}</p>}
            </div>
            <p className="mt-2 text-sm text-gray-800">{r.explanation}</p>
          </div>
        ))}
      </div>
    </div>
  );
}
