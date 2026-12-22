import { useEffect, useState } from "react";
import Markdown from "react-markdown";
import { useParams } from "react-router-dom";
import { api, download, SOURCES, type PaperSummary, type Project, type Review, type VerifyResult } from "../api";
import { Empty, ErrorBox, MethodBadge, Notice, PageHeader, Spinner, StatusBadge, useAction, useLoad } from "../components/ui";

interface VerifyResponse { overall_status: string; counts: Record<string, number>; duplicates: number[][]; results: VerifyResult[] }

export default function LiteratureReview() {
  const { pid = "" } = useParams();
  const project = useLoad(() => api.get<Project>(`/api/projects/${pid}`), [pid]);
  const reviews = useLoad(() => api.get<Review[]>(`/api/projects/${pid}/literature-reviews`), [pid]);
  const papers = useLoad(() => api.get<PaperSummary[]>(`/api/projects/${pid}/papers`), [pid]);
  const [current, setCurrent] = useState<Review | null>(null);
  const [verify, setVerify] = useState<VerifyResponse | null>(null);
  const [p, setP] = useState({ research_topic: "", desired_length: "medium", citation_style: "Vancouver", language: "English",
    year_from: "", year_to: "", open_access_only: false, full_text_only: false, source_databases: [] as string[], selected: [] as string[] });
  const gen = useAction();
  const ver = useAction();

  useEffect(() => { if (reviews.data?.length && !current) setCurrent(reviews.data[0]); }, [reviews.data, current]);
  useEffect(() => { if (project.data) setP((x) => ({ ...x, research_topic: x.research_topic || project.data!.research_topic })); }, [project.data]);

  async function generate(e: React.FormEvent) {
    e.preventDefault();
    const body = {
      research_topic: p.research_topic || undefined, desired_length: p.desired_length, citation_style: p.citation_style, language: p.language,
      year_from: p.year_from ? +p.year_from : undefined, year_to: p.year_to ? +p.year_to : undefined,
      open_access_only: p.open_access_only, full_text_only: p.full_text_only,
      source_databases: p.source_databases.length ? p.source_databases : undefined,
      selected_papers: p.selected.length ? p.selected : undefined,
    };
    const r = await gen.run(() => api.post<Review>(`/api/projects/${pid}/literature-review`, body));
    if (r) {
      setCurrent(r);
      setVerify(null);
      reviews.reload();
    }
  }

  async function runVerify() {
    if (!current) return;
    const r = await ver.run(() => api.post<VerifyResponse>("/api/citations/verify", { review_id: current.id }));
    if (r) {
      setVerify(r);
      setCurrent({ ...current, verification_status: r.overall_status, verification_report: r.results });
    }
  }

  const analyzed = (papers.data ?? []).filter((x) => x.analyzed);
  const report = verify?.results ?? current?.verification_report ?? [];
  const toggle = (list: string[], v: string) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);

  return (
    <div>
      <PageHeader title="Literature Review" subtitle="Citation-backed review generated only from the retrieved evidence." />
      <ErrorBox error={gen.error || reviews.error} />
      <form className="card mb-6 space-y-4" onSubmit={generate}>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="sm:col-span-2 lg:col-span-4">
            <label className="label">Research topic</label>
            <input className="input" value={p.research_topic} onChange={(e) => setP({ ...p, research_topic: e.target.value })} />
          </div>
          <div><label className="label">Length</label>
            <select className="input" value={p.desired_length} onChange={(e) => setP({ ...p, desired_length: e.target.value })}>
              <option value="short">Short (~800 words)</option><option value="medium">Medium (~1,500 words)</option><option value="long">Long (~2,500 words)</option>
            </select></div>
          <div><label className="label">Citation style</label>
            <select className="input" value={p.citation_style} onChange={(e) => setP({ ...p, citation_style: e.target.value })}>
              {["Vancouver", "APA", "Harvard", "AMA", "IEEE"].map((s) => <option key={s}>{s}</option>)}
            </select></div>
          <div><label className="label">Language</label><input className="input" value={p.language} onChange={(e) => setP({ ...p, language: e.target.value })} /></div>
          <div className="flex gap-2">
            <div><label className="label">Year from</label><input className="input" type="number" value={p.year_from} onChange={(e) => setP({ ...p, year_from: e.target.value })} /></div>
            <div><label className="label">Year to</label><input className="input" type="number" value={p.year_to} onChange={(e) => setP({ ...p, year_to: e.target.value })} /></div>
          </div>
        </div>
        <details>
          <summary className="cursor-pointer text-sm font-medium text-gray-700">More options (sources, access, paper selection)</summary>
          <div className="mt-3 space-y-3">
            <div className="flex flex-wrap gap-4">
              <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={p.open_access_only} onChange={(e) => setP({ ...p, open_access_only: e.target.checked })} />Open access only</label>
              <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={p.full_text_only} onChange={(e) => setP({ ...p, full_text_only: e.target.checked })} />Full text only</label>
            </div>
            <div className="flex flex-wrap gap-3">
              <span className="label w-full">Source databases (none = all)</span>
              {SOURCES.map((s) => (
                <label key={s.id} className="flex items-center gap-1.5 text-sm">
                  <input type="checkbox" checked={p.source_databases.includes(s.id)} onChange={() => setP({ ...p, source_databases: toggle(p.source_databases, s.id) })} />{s.label}
                </label>
              ))}
            </div>
            <div>
              <span className="label">Selected papers (none = top analysed papers)</span>
              {analyzed.length === 0 ? <p className="text-xs text-gray-500">No analysed papers yet — build the evidence matrix first.</p> : (
                <div className="max-h-56 space-y-1 overflow-y-auto rounded-lg border border-black/10 p-2">
                  {analyzed.map((x) => (
                    <label key={x.id} className="flex items-start gap-2 text-xs">
                      <input type="checkbox" className="mt-0.5" checked={p.selected.includes(x.id)} onChange={() => setP({ ...p, selected: toggle(p.selected, x.id) })} />
                      <span>{x.title} <span className="text-gray-500">({x.year ?? "n.d."})</span></span>
                    </label>
                  ))}
                </div>
              )}
            </div>
          </div>
        </details>
        <div className="flex items-center gap-3">
          <button className="btn" disabled={gen.busy}>Generate literature review</button>
          {gen.busy && <Spinner label="Synthesising evidence…" />}
        </div>
      </form>

      {reviews.data && reviews.data.length > 1 && (
        <div className="mb-4">
          <label className="label">Previous reviews</label>
          <select className="input max-w-xl" value={current?.id} onChange={(e) => { setCurrent(reviews.data!.find((r) => r.id === e.target.value) ?? null); setVerify(null); }}>
            {reviews.data.map((r) => <option key={r.id} value={r.id}>{new Date(r.created_at).toLocaleString()} · {r.citation_style} · {r.source_count} sources · {r.verification_status}</option>)}
          </select>
        </div>
      )}

      {!current ? <Empty>No review yet. Build the evidence matrix (and optionally gaps and questions), then generate a review.</Empty> : (
        <div className="grid gap-4 xl:grid-cols-3">
          <article className="card prose-review xl:col-span-2">
            <div className="mb-3 flex flex-wrap items-center gap-2 not-prose">
              <MethodBadge method={current.generation_method} />
              <StatusBadge value={current.verification_status} />
              <span className="text-xs text-gray-500">{current.source_count} sources · {current.citation_style}</span>
            </div>
            <Markdown>{current.content}</Markdown>
          </article>
          <aside className="space-y-4">
            <div className="card">
              <h3 className="mb-2 font-semibold">Citation verification</h3>
              <p className="mb-3 text-xs text-gray-600">Checks each reference against Crossref / OpenAlex / PubMed / Europe PMC by DOI, PMID or PMCID, and compares title, first author and year.</p>
              <button className="btn" onClick={runVerify} disabled={ver.busy}>Verify citations</button>
              {ver.busy && <div className="mt-2"><Spinner label="Looking up registries…" /></div>}
              <ErrorBox error={ver.error} />
              {verify && (
                <p className="mt-3 text-sm">{Object.entries(verify.counts).filter(([, v]) => v).map(([k, v]) => `${v} ${k.replace(/_/g, " ")}`).join(" · ")}
                  {verify.duplicates.length > 0 && <span className="text-amber-800"> · {verify.duplicates.length} duplicate group(s)</span>}</p>
              )}
              {report.length > 0 && (
                <ul className="mt-3 max-h-[28rem] space-y-2 overflow-y-auto text-xs">
                  {report.map((r, i) => (
                    <li key={i} className="rounded-lg bg-gray-50 p-2">
                      <StatusBadge value={r.status} />
                      <p className="mt-1">{r.title}</p>
                      <p className="text-gray-500">{r.message}{r.verified_via ? ` (${r.verified_via})` : ""}</p>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            {current.methodology.guardrail_issues.length > 0 && (
              <Notice tone="warn">
                <b>Guardrail notes</b>
                <ul className="mt-1 list-disc pl-4 text-xs">{current.methodology.guardrail_issues.map((g, i) => <li key={i}>{g.type.replace(/_/g, " ")} — {g.section}: {g.detail}</li>)}</ul>
              </Notice>
            )}
            <div className="card space-y-2">
              <h3 className="font-semibold">Download</h3>
              {["literature_review.pdf", "literature_review.docx", "literature_review.md", "references.json"].map((f) => (
                <button key={f} className="btn-secondary w-full justify-center" onClick={() => gen.run(() => download(`/api/projects/${pid}/export?file=${f}`, f))}>{f}</button>
              ))}
            </div>
          </aside>
        </div>
      )}
    </div>
  );
}
