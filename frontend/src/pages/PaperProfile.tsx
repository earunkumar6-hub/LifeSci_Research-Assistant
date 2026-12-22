import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, type PaperProfile as Profile } from "../api";
import { ErrorBox, MethodBadge, Notice, PageHeader, Spinner, paperIds, useAction, useLoad } from "../components/ui";

const FIELD_LABELS: [string, string][] = [
  ["research_question", "Research question"], ["objective", "Objective"], ["hypothesis", "Hypothesis"],
  ["study_design", "Study design"], ["population", "Population"], ["sample_size", "Sample size"],
  ["model_organism", "Model organism"], ["cell_line", "Cell line"], ["intervention", "Intervention"],
  ["exposure", "Exposure"], ["control", "Control"], ["dataset", "Dataset"], ["methodology", "Methodology"],
  ["assays", "Assays"], ["outcomes", "Outcomes"], ["key_findings", "Key findings"], ["limitations", "Limitations"],
  ["conclusion", "Conclusion"], ["future_work", "Future work"],
];
const REF_NUM = /^\s*[[(]?(\d{1,3})[\])]?\s?\.?\s+/; // "1 . ", "12. ", "[3] ", "(4) "

export default function PaperProfile() {
  const { pid = "", paperId = "" } = useParams();
  const nav = useNavigate();
  const { data: p, error, loading, reload } = useLoad(() => api.get<Profile>(`/api/papers/${paperId}`), [paperId]);
  const act = useAction();
  const [showRefs, setShowRefs] = useState(false);

  async function analyze() {
    await act.run(() => api.post(`/api/papers/${paperId}/analyze`));
    reload();
  }
  async function related() {
    const r = await act.run(() => api.post<{ papers: unknown[] }>(`/api/papers/${paperId}/related-search`, { max_results: 30 }));
    if (r) nav(`/projects/${pid}/search`);
  }
  async function remove() {
    if (!window.confirm("Delete this paper (and its stored PDF, if uploaded)?")) return;
    const r = await act.run(() => api.del(`/api/papers/${paperId}`));
    if (r) nav(`/projects/${pid}/papers`);
  }

  if (loading && !p) return <Spinner label="Loading paper…" />;
  if (!p) return <ErrorBox error={error} />;
  const a = p.analysis as Record<string, string | null>;
  const analyzed = Boolean(a.extraction_method);

  return (
    <div>
      <PageHeader
        title="Paper Profile"
        actions={
          <>
            <button className="btn" onClick={analyze} disabled={act.busy}>{analyzed ? "Re-analyze" : "Analyze paper"}</button>
            <Link className="btn-secondary" to={`/projects/${pid}/papers/${paperId}/similarity`}>Similarity analysis</Link>
            {p.origin === "upload" && <button className="btn-secondary" onClick={related} disabled={act.busy}>Search related literature</button>}
            <button className="btn-secondary text-red-700" onClick={remove} disabled={act.busy}>Delete</button>
          </>
        }
      />
      <ErrorBox error={act.error} />
      {act.busy && <div className="mb-3"><Spinner label="Working…" /></div>}

      <div className="card mb-4">
        <h2 className="text-lg font-semibold">{p.title}</h2>
        <p className="mt-1 text-sm text-gray-700">{p.authors.join(", ") || "Unknown authors"}</p>
        <p className="text-sm text-gray-600">{p.journal || "Unknown journal"} · {p.year ?? "n.d."} · {p.publication_type || p.study_type || ""}</p>
        <div className="mt-2">{paperIds(p)}</div>
        {p.affiliations.length > 0 && <p className="mt-2 text-xs text-gray-500">Affiliations: {p.affiliations.slice(0, 4).join("; ")}</p>}
        {p.keywords.length > 0 && <p className="mt-1 text-xs text-gray-500">Keywords: {p.keywords.join(", ")}</p>}
        {p.abstract && <p className="mt-3 text-sm leading-relaxed text-gray-800">{p.abstract}</p>}
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <div className="card xl:col-span-2">
          <div className="mb-3 flex items-center gap-2">
            <h3 className="font-semibold">Extracted scientific content</h3>
            <MethodBadge method={a.extraction_method ?? undefined} />
          </div>
          {!analyzed ? (
            <Notice>This paper has not been analyzed yet. Click “Analyze paper”.</Notice>
          ) : (
            <dl className="grid gap-x-4 gap-y-2 text-sm sm:grid-cols-[10rem_1fr]">
              {FIELD_LABELS.map(([k, label]) => (
                <div key={k} className="contents">
                  <dt className="font-medium text-gray-600">{label}</dt>
                  <dd className={a[k] ? "text-gray-900" : "text-gray-400"}>{a[k] || "Not reported / not found"}</dd>
                </div>
              ))}
            </dl>
          )}
          {p.evidence.length > 0 && (
            <div className="mt-4">
              <h4 className="mb-2 text-sm font-semibold">Evidence (claim → verbatim source sentence)</h4>
              <ul className="space-y-2 text-sm">
                {p.evidence.map((e, i) => (
                  <li key={i} className="rounded-lg bg-gray-50 p-2">
                    <p>{e.claim}</p>
                    {e.evidence_text && <p className="mt-1 text-xs text-gray-600">“{e.evidence_text}” <span className="text-gray-400">({e.section}, match {e.confidence.toFixed(2)})</span></p>}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
        <div className="space-y-4">
          <div className="card">
            <h3 className="mb-2 font-semibold">Sections</h3>
            {p.sections.length === 0 ? (
              <p className="text-sm text-gray-500">{p.origin === "upload" ? "No sections detected." : "Abstract only — full text is fetched from PMC when the evidence matrix is built (open-access papers)."}</p>
            ) : (
              <ul className="space-y-1 text-sm">
                {p.sections.map((s) => (
                  <li key={s.id} className="flex justify-between gap-2" title={s.preview}>
                    <span>{s.section_type.replace(/_/g, " ")}</span>
                    <span className="text-xs text-gray-500">{s.page_number ? `p.${s.page_number} · ` : ""}{s.chars.toLocaleString()} chars</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
          {p.similar.length > 0 && (
            <div className="card">
              <h3 className="mb-2 font-semibold">Most similar (last run)</h3>
              <ul className="space-y-1 text-sm">
                {p.similar.slice(0, 5).map((s) => (
                  <li key={s.paper_id}>
                    <Link className="text-blue-800 hover:underline" to={`/projects/${pid}/papers/${s.paper_id}`}>{s.title}</Link>
                    <span className="ml-1 text-xs text-gray-500">{s.similarity_score.toFixed(2)}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {p.references.length > 0 && (
            <div className="card">
              <button className="font-semibold" onClick={() => setShowRefs(!showRefs)}>References ({p.references.length}) {showRefs ? "▾" : "▸"}</button>
              {showRefs && (
                <ol className="mt-2 max-h-96 space-y-1 overflow-y-auto text-xs text-gray-700">
                  {p.references.map((r, i) => {
                    const m = r.match(REF_NUM); // keep the paper's own number, shown once in an aligned column
                    return (
                      <li key={i} className="grid grid-cols-[2rem_1fr] gap-1">
                        <span className="text-right tabular-nums text-gray-500">{m ? m[1] : i + 1}.</span>
                        <span className="min-w-0 break-words">{m ? r.slice(m[0].length) : r}</span>
                      </li>
                    );
                  })}
                </ol>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
