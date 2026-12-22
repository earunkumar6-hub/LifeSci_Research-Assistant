import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, type PaperProfile } from "../api";
import { ErrorBox, PageHeader, Spinner, useAction } from "../components/ui";

export default function PaperUpload() {
  const { pid = "" } = useParams();
  const nav = useNavigate();
  const [file, setFile] = useState<File | null>(null);
  const [analyze, setAnalyze] = useState(true);
  const [step, setStep] = useState("");
  const [result, setResult] = useState<(PaperProfile & { sections_detected: string[] }) | null>(null);
  const { busy, error, run } = useAction();

  async function upload(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return;
    const out = await run(async () => {
      setStep("Uploading and extracting text…");
      const form = new FormData();
      form.append("project_id", pid);
      form.append("file", file);
      const paper = await api.upload<PaperProfile & { sections_detected: string[] }>("/api/papers/upload", form);
      if (analyze) {
        setStep("Extracting scientific content…");
        await api.post(`/api/papers/${paper.id}/analyze`);
      }
      return paper;
    });
    setStep("");
    if (out) setResult(out);
  }

  return (
    <div className="max-w-2xl">
      <PageHeader title="Paper Upload" subtitle="Upload an existing paper (PDF, max 25 MB). Files are stored privately inside this project." />
      <ErrorBox error={error} />
      <form className="card space-y-4" onSubmit={upload}>
        <div>
          <label className="label" htmlFor="pdf">PDF file</label>
          <input id="pdf" type="file" accept="application/pdf,.pdf" className="block text-sm"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          <p className="mt-1 text-xs text-gray-500">Scanned (image-only) PDFs are not supported; text must be extractable.</p>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={analyze} onChange={(e) => setAnalyze(e.target.checked)} />
          Analyze immediately (objective, methods, population, findings, limitations…)
        </label>
        <div className="flex items-center gap-3">
          <button className="btn" disabled={!file || busy}>Upload</button>
          {busy && <Spinner label={step} />}
        </div>
      </form>
      {result && (
        <div className="card mt-4 space-y-2 text-sm">
          <p className="font-medium">✓ Uploaded: {result.title}</p>
          <p className="text-gray-600">
            Sections detected: {result.sections_detected.join(", ") || "none"} · {String(result.analysis.page_count ?? "?")} pages ·{" "}
            {String(result.analysis.reference_count ?? 0)} references
          </p>
          {result.doi && <p className="text-gray-600">DOI: {result.doi} {result.analysis.metadata_verified_via ? "(metadata verified via Crossref)" : ""}</p>}
          <div className="flex flex-wrap gap-2 pt-2">
            <button className="btn" onClick={() => nav(`/projects/${pid}/papers/${result.id}`)}>Open paper profile</button>
            <Link className="btn-secondary" to={`/projects/${pid}/papers/${result.id}/similarity`}>Find similar papers</Link>
          </div>
        </div>
      )}
    </div>
  );
}
