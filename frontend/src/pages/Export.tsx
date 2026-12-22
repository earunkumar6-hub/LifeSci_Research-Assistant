import { useParams } from "react-router-dom";
import { download } from "../api";
import { ErrorBox, PageHeader, Spinner, useAction } from "../components/ui";

const FILES: [string, string][] = [
  ["literature_review.pdf", "Latest literature review as PDF"],
  ["literature_review.docx", "Latest literature review as Word document"],
  ["literature_review.md", "Latest literature review as Markdown"],
  ["references.json", "Reference list with verification results"],
  ["evidence_matrix.csv", "Evidence matrix (all analysed papers)"],
  ["research_gaps.json", "Potential research gaps with supporting papers"],
  ["paper_analysis.json", "Structured analysis of every analysed paper"],
  ["bundle.zip", "Everything above in one archive"],
];

export default function Export() {
  const { pid = "" } = useParams();
  const { busy, error, run } = useAction();
  return (
    <div className="max-w-3xl">
      <PageHeader title="Export" subtitle="Downloads are generated on demand from the current project state." />
      <ErrorBox error={error} />
      {busy && <div className="mb-3"><Spinner label="Preparing file…" /></div>}
      <div className="card divide-y divide-black/5 p-0">
        {FILES.map(([f, desc]) => (
          <div key={f} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
            <div>
              <p className="font-mono text-sm">{f}</p>
              <p className="text-xs text-gray-600">{desc}</p>
            </div>
            <button className="btn-secondary" disabled={busy} onClick={() => run(() => download(`/api/projects/${pid}/export?file=${f}`, f))}>Download</button>
          </div>
        ))}
      </div>
      <p className="mt-3 text-xs text-gray-500">Generated content is AI-assisted and must be reviewed by a human before academic submission.</p>
    </div>
  );
}
