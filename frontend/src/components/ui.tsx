import { useEffect, useState, type ReactNode } from "react";

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-gray-600">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

export function ErrorBox({ error }: { error: string | null }) {
  if (!error) return null;
  return (
    <div role="alert" className="mb-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
      {error}
    </div>
  );
}

export function Notice({ children, tone = "info" }: { children: ReactNode; tone?: "info" | "warn" }) {
  const cls = tone === "warn" ? "border-amber-200 bg-amber-50 text-amber-900" : "border-blue-200 bg-blue-50 text-blue-900";
  return <div className={`mb-4 rounded-lg border px-3 py-2 text-sm ${cls}`}>{children}</div>;
}

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="inline-flex items-center gap-2 text-sm text-gray-600">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-blue-600 border-t-transparent" />
      {label}
    </span>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="rounded-xl border border-dashed border-black/15 p-8 text-center text-sm text-gray-500">{children}</div>;
}

const CONF: Record<string, string> = { high: "bg-green-100 text-green-800", medium: "bg-amber-100 text-amber-900", low: "bg-gray-100 text-gray-700" };
export function ConfidenceBadge({ value }: { value: string }) {
  return <span className={`badge ${CONF[value] ?? CONF.low}`}>confidence: {value}</span>;
}

const STATUS: Record<string, [string, string]> = {
  verified: ["bg-green-100 text-green-800", "✓"],
  partially_verified: ["bg-amber-100 text-amber-900", "!"],
  mismatch: ["bg-amber-100 text-amber-900", "!"],
  not_found: ["bg-red-100 text-red-800", "✕"],
  unverified: ["bg-gray-100 text-gray-700", "?"],
  unverifiable: ["bg-gray-100 text-gray-700", "?"],
  error: ["bg-red-100 text-red-800", "✕"],
};
export function StatusBadge({ value }: { value: string }) {
  const [cls, icon] = STATUS[value] ?? STATUS.unverified;
  return (
    <span className={`badge ${cls}`}>
      <span aria-hidden className="mr-1">{icon}</span>
      {value.replace(/_/g, " ")}
    </span>
  );
}

export function MethodBadge({ method }: { method?: string }) {
  if (!method) return null;
  return method === "llm" ? (
    <span className="badge bg-violet-100 text-violet-800">AI-generated</span>
  ) : (
    <span className="badge bg-gray-100 text-gray-700" title="Rule-based extraction (OpenAI not configured or unavailable)">heuristic</span>
  );
}

/** Runs an async loader, exposing data / error / loading / reload. */
export function useLoad<T>(loader: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let alive = true;
    setLoading(true);
    loader()
      .then((d) => alive && (setData(d), setError(null)))
      .catch((e: Error) => alive && setError(e.message))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  return { data, setData, error, setError, loading, reload: () => setTick((t) => t + 1) };
}

/** Wraps an async action with busy + error state. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function run<T>(fn: () => Promise<T>): Promise<T | undefined> {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError((e as Error).message);
      return undefined;
    } finally {
      setBusy(false);
    }
  }
  return { busy, error, run, setError };
}

export function paperIds(p: { doi?: string | null; pmid?: string | null; pmcid?: string | null }) {
  return (
    <span className="flex flex-wrap gap-x-3 text-xs text-gray-500">
      {p.doi && (
        <a className="hover:underline" href={`https://doi.org/${p.doi}`} target="_blank" rel="noreferrer">
          DOI: {p.doi}
        </a>
      )}
      {p.pmid && (
        <a className="hover:underline" href={`https://pubmed.ncbi.nlm.nih.gov/${p.pmid}/`} target="_blank" rel="noreferrer">
          PMID: {p.pmid}
        </a>
      )}
      {p.pmcid && (
        <a className="hover:underline" href={`https://pmc.ncbi.nlm.nih.gov/articles/${p.pmcid}/`} target="_blank" rel="noreferrer">
          {p.pmcid}
        </a>
      )}
    </span>
  );
}
