/* Small SVG chart kit following the dataviz method: thin marks (<=24px bars, 4px rounded data-end), 2px surface gaps
   between stacked segments, hairline solid grid, hover tooltips, legend for >=2 series, and a table view for every chart. */
import { useEffect, useRef, useState, type ReactNode } from "react";

export interface Series { key: string; label: string; color: string }

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [w, setW] = useState(600);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(260, e.contentRect.width)));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

function niceMax(v: number) {
  if (v <= 0) return 1;
  const mag = 10 ** Math.floor(Math.log10(v));
  const n = v / mag;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * mag;
}

export function compact(v: number, money = false) {
  const p = money ? "$" : "";
  if (money && v === 0) return "$0";
  if (money && v < 1) return `$${v.toFixed(v < 0.01 ? 4 : 3)}`;
  if (Math.abs(v) >= 1e6) return `${p}${(v / 1e6).toFixed(1)}M`;
  if (Math.abs(v) >= 1e3) return `${p}${(v / 1e3).toFixed(1)}K`;
  return `${p}${money ? v.toFixed(2) : Math.round(v).toLocaleString()}`;
}

/** Path for a bar with 4px rounded data-end (top) and a square baseline. */
function barPath(x: number, y: number, w: number, h: number, r = 4) {
  const rr = Math.min(r, h, w / 2);
  return `M${x},${y + h} V${y + rr} Q${x},${y} ${x + rr},${y} H${x + w - rr} Q${x + w},${y} ${x + w},${y + rr} V${y + h} Z`;
}

function hbarPath(x: number, y: number, w: number, h: number, r = 4) {
  const rr = Math.min(r, w, h / 2);
  return `M${x},${y} H${x + w - rr} Q${x + w},${y} ${x + w},${y + rr} V${y + h - rr} Q${x + w},${y + h} ${x + w - rr},${y + h} H${x} Z`;
}

function Tooltip({ x, y, children }: { x: number; y: number; children: ReactNode }) {
  return (
    <div className="pointer-events-none absolute z-10 -translate-x-1/2 -translate-y-full rounded-md border border-black/10 bg-white px-2 py-1 text-xs shadow"
      style={{ left: x, top: y - 6 }}>
      {children}
    </div>
  );
}

export function ChartCard({ title, subtitle, legend, table, children }:
  { title: string; subtitle?: string; legend?: Series[]; table: { head: string[]; rows: (string | number)[][] }; children: ReactNode }) {
  const [showTable, setShowTable] = useState(false);
  return (
    <div className="card" style={{ background: "var(--surface-1)" }}>
      <div className="mb-2 flex items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>{title}</h3>
          {subtitle && <p className="text-xs" style={{ color: "var(--text-secondary)" }}>{subtitle}</p>}
        </div>
        <button className="text-xs text-blue-700 hover:underline" onClick={() => setShowTable(!showTable)}>
          {showTable ? "Chart view" : "Table view"}
        </button>
      </div>
      {legend && legend.length > 1 && (
        <div className="mb-2 flex flex-wrap gap-3 text-xs" style={{ color: "var(--text-secondary)" }}>
          {legend.map((s) => (
            <span key={s.key} className="inline-flex items-center gap-1.5">
              <span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: s.color }} />{s.label}
            </span>
          ))}
        </div>
      )}
      {showTable ? (
        <div className="max-h-72 overflow-auto">
          <table className="w-full text-xs" style={{ fontVariantNumeric: "tabular-nums" }}>
            <thead><tr>{table.head.map((h) => <th key={h} className="border-b border-black/10 py-1 pr-3 text-left font-medium">{h}</th>)}</tr></thead>
            <tbody>{table.rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j} className="border-b border-black/5 py-1 pr-3">{c}</td>)}</tr>)}</tbody>
          </table>
        </div>
      ) : children}
    </div>
  );
}

/** Columns over a category axis (e.g. days). One series -> single color; several -> stacked with 2px gaps. */
export function Columns({ data, series, format = (v: number) => compact(v), height = 200 }:
  { data: ({ label: string } & Record<string, number | string>)[]; series: Series[]; format?: (v: number) => string; height?: number }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const m = { l: 44, r: 8, t: 10, b: 24 };
  const iw = width - m.l - m.r, ih = height - m.t - m.b;
  const totals = data.map((d) => series.reduce((s, k) => s + (Number(d[k.key]) || 0), 0));
  const max = niceMax(Math.max(0, ...totals));
  const band = data.length ? iw / data.length : iw;
  const bw = Math.min(24, band * 0.6);
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => t * max);
  const every = Math.ceil(data.length / Math.max(1, Math.floor(iw / 64)));
  const y = (v: number) => m.t + ih - (v / max) * ih;

  return (
    <div ref={ref} className="relative" onMouseLeave={() => setHover(null)}>
      <svg width={width} height={height} role="img" aria-label="column chart">
        {ticks.map((t) => (
          <g key={t}>
            <line x1={m.l} x2={width - m.r} y1={y(t)} y2={y(t)} stroke={t === 0 ? "var(--axis)" : "var(--grid)"} strokeWidth={1} />
            <text x={m.l - 6} y={y(t)} dy="0.32em" textAnchor="end" fontSize={10} fill="var(--text-muted)" style={{ fontVariantNumeric: "tabular-nums" }}>{format(t)}</text>
          </g>
        ))}
        {data.map((d, i) => {
          const cx = m.l + band * i + band / 2;
          let acc = 0;
          const segs = series.map((s, si) => {
            const v = Number(d[s.key]) || 0;
            if (v <= 0) return null;
            const top = y(acc + v), bottom = y(acc);
            acc += v;
            const isTop = series.slice(si + 1).every((n) => !(Number(d[n.key]) > 0));
            const h = Math.max(0, bottom - top - (acc - v > 0 ? 2 : 0)); // 2px surface gap above the segment below
            return isTop
              ? <path key={s.key} d={barPath(cx - bw / 2, top, bw, h)} fill={s.color} />
              : <rect key={s.key} x={cx - bw / 2} y={top} width={bw} height={h} fill={s.color} />;
          });
          return (
            <g key={d.label} opacity={hover === null || hover === i ? 1 : 0.55}>
              {segs}
              <rect x={m.l + band * i} y={m.t} width={band} height={ih} fill="transparent" onMouseEnter={() => setHover(i)} />
              {i % every === 0 && <text x={cx} y={height - 8} textAnchor="middle" fontSize={10} fill="var(--text-muted)">{d.label}</text>}
            </g>
          );
        })}
      </svg>
      {hover !== null && data[hover] && (
        <Tooltip x={m.l + band * hover + band / 2} y={y(totals[hover])}>
          <p className="font-medium">{data[hover].label}</p>
          {series.map((s) => (
            <p key={s.key} className="flex items-center gap-1.5">
              {series.length > 1 && <span className="inline-block h-2 w-2 rounded-sm" style={{ background: s.color }} />}
              {series.length > 1 ? `${s.label}: ` : ""}{format(Number(data[hover][s.key]) || 0)}
            </p>
          ))}
        </Tooltip>
      )}
    </div>
  );
}

/** Horizontal bars for nominal categories: one color (slot 1), value at the tip. */
export function HBars({ data, color, format = (v: number) => compact(v) }:
  { data: { label: string; value: number }[]; color: string; format?: (v: number) => string }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const labelW = Math.min(170, width * 0.4), valueW = 56, row = 30, bh = 16;
  const max = Math.max(0, ...data.map((d) => d.value)) || 1;
  const iw = width - labelW - valueW;
  const height = data.length * row + 4;
  return (
    <div ref={ref} className="relative" onMouseLeave={() => setHover(null)}>
      <svg width={width} height={height} role="img" aria-label="bar chart">
        <line x1={labelW} x2={labelW} y1={0} y2={height} stroke="var(--axis)" />
        {data.map((d, i) => {
          const w = (d.value / max) * iw;
          const yy = i * row + (row - bh) / 2;
          return (
            <g key={d.label} opacity={hover === null || hover === i ? 1 : 0.55} onMouseEnter={() => setHover(i)}>
              <rect x={0} y={i * row} width={width} height={row} fill="transparent" />
              <text x={labelW - 8} y={yy + bh / 2} dy="0.32em" textAnchor="end" fontSize={11} fill="var(--text-secondary)">
                {d.label.length > 26 ? `${d.label.slice(0, 25)}…` : d.label}
              </text>
              {w > 0 && <path d={hbarPath(labelW, yy, Math.max(w, 2), bh)} fill={color} />}
              <text x={labelW + w + 6} y={yy + bh / 2} dy="0.32em" fontSize={11} fill="var(--text-primary)" style={{ fontVariantNumeric: "tabular-nums" }}>{format(d.value)}</text>
            </g>
          );
        })}
      </svg>
      {hover !== null && data[hover] && (
        <Tooltip x={labelW + ((data[hover].value / max) * iw) / 2} y={hover * row + 4}>
          <p className="font-medium">{data[hover].label}</p><p>{format(data[hover].value)}</p>
        </Tooltip>
      )}
    </div>
  );
}

/** Meter: fill carries severity, track is a lighter step of the same ramp; always paired with a text label. */
export function Meter({ percent, label }: { percent: number; label: string }) {
  const color = percent >= 100 ? "var(--status-critical)" : percent >= 80 ? "var(--status-warning)" : "var(--series-1)";
  const state = percent >= 100 ? "⛔ Limit reached" : percent >= 80 ? "⚠ Approaching limit" : "✓ Within budget";
  return (
    <div>
      <div className="mb-1 flex justify-between text-xs" style={{ color: "var(--text-secondary)" }}>
        <span>{label}</span><span>{state} · {percent.toFixed(1)}%</span>
      </div>
      <div className="h-2.5 w-full overflow-hidden rounded-full" style={{ background: "var(--meter-track)" }}>
        <div className="h-full rounded-full" style={{ width: `${Math.min(100, percent)}%`, background: color }} />
      </div>
    </div>
  );
}
