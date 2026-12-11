// Stacked bars: messages and comments per hour over the last 24 hours.
// Series colours are validated for the dark panel surface; a legend and a
// table toggle carry identity and values so colour is never the only cue.
import { useMemo, useState } from "react";
import type { Stats } from "@/lib/api";
import { cn } from "@/lib/utils";

const W = 720;
const H = 200;
const PAD = { top: 12, right: 8, bottom: 26, left: 32 };
const SERIES = [
  { key: "messenger" as const, label: "Messenger", color: "var(--color-series-messenger)" },
  { key: "comment" as const, label: "Comments", color: "var(--color-series-comment)" },
];

// Counts are whole numbers, so the top tick is even and the midpoint stays an integer.
function niceMax(v: number) {
  if (v <= 4) return 4;
  const step = Math.pow(10, Math.floor(Math.log10(v)));
  const m = Math.ceil(v / step) * step;
  return m % 2 === 0 ? m : m + (step === 1 ? 1 : step);
}

function hourLabel(ts: number) {
  return new Date(ts * 1000).toLocaleTimeString(undefined, { hour: "numeric" });
}

export function ActivityChart({ data }: { data: Stats["hourly_24h"] }) {
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);

  const max = useMemo(() => niceMax(Math.max(0, ...data.map((d) => d.messenger + d.comment))), [data]);
  const innerW = W - PAD.left - PAD.right;
  const innerH = H - PAD.top - PAD.bottom;
  const slot = innerW / data.length;
  const barW = Math.max(4, slot - 6);
  const y = (v: number) => PAD.top + innerH - (v / max) * innerH;
  const ticks = [0, max / 2, max];
  const total = data.reduce((s, d) => s + d.messenger + d.comment, 0);

  return (
    <div>
      <div className="mb-3 flex items-center justify-between">
        <div className="flex items-center gap-4 text-xs text-ink-2">
          {SERIES.map((s) => (
            <span key={s.key} className="inline-flex items-center gap-1.5">
              <span className="size-2.5 rounded-[3px]" style={{ background: s.color }} />
              {s.label}
            </span>
          ))}
        </div>
        <button onClick={() => setTable((t) => !t)} className="rounded-md px-2 py-1 text-xs text-ink-3 transition-colors hover:bg-hover hover:text-ink">
          {table ? "Show chart" : "Show table"}
        </button>
      </div>

      {table ? (
        <div className="max-h-56 overflow-y-auto rounded-lg border border-line">
          <table className="w-full text-xs">
            <thead className="sticky top-0 bg-panel-2 text-ink-3">
              <tr><th className="px-3 py-2 text-left font-medium">Hour</th><th className="px-3 py-2 text-right font-medium">Messenger</th><th className="px-3 py-2 text-right font-medium">Comments</th></tr>
            </thead>
            <tbody>
              {data.map((d) => (
                <tr key={d.hour_start} className="border-t border-line">
                  <td className="px-3 py-1.5 text-ink-2">{hourLabel(d.hour_start)}</td>
                  <td className="px-3 py-1.5 text-right">{d.messenger}</td>
                  <td className="px-3 py-1.5 text-right">{d.comment}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="relative">
          <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img"
            aria-label={`Messages and comments per hour, last 24 hours: ${total} in total`}>
            {ticks.map((t) => (
              <g key={t}>
                <line x1={PAD.left} x2={W - PAD.right} y1={y(t)} y2={y(t)} stroke={t === 0 ? "var(--line-strong)" : "var(--line)"} strokeWidth={1} />
                <text x={PAD.left - 8} y={y(t)} dy="0.32em" textAnchor="end" fontSize={10} fill="var(--ink-3)">{t}</text>
              </g>
            ))}
            {data.map((d, i) => {
              const x = PAD.left + i * slot + (slot - barW) / 2;
              let base = 0;
              const segs = SERIES.map((s) => {
                const v = d[s.key];
                const seg = { s, v, y0: y(base), y1: y(base + v) };
                base += v;
                return seg;
              }).filter((g) => g.v > 0);
              return (
                <g key={d.hour_start}>
                  {segs.map((g, j) => {
                    const top = j === segs.length - 1;
                    const h = Math.max(0, g.y0 - g.y1 - (j > 0 ? 2 : 0)); // 2px surface gap between segments
                    const r = top ? Math.min(4, barW / 2, h) : 0;
                    const yTop = g.y1;
                    // rounded top only on the uppermost segment, square at the baseline
                    const path = `M${x},${yTop + h} V${yTop + r} Q${x},${yTop} ${x + r},${yTop} H${x + barW - r} Q${x + barW},${yTop} ${x + barW},${yTop + r} V${yTop + h} Z`;
                    return <path key={g.s.key} d={path} fill={g.s.color} opacity={hover == null || hover === i ? 1 : 0.45} />;
                  })}
                  {i % 4 === 0 && (
                    <text x={x + barW / 2} y={H - 8} textAnchor="middle" fontSize={10} fill="var(--ink-3)">{hourLabel(d.hour_start)}</text>
                  )}
                  <rect x={PAD.left + i * slot} y={PAD.top} width={slot} height={innerH} fill="transparent"
                    onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} />
                </g>
              );
            })}
          </svg>
          {hover != null && (
            <div
              className={cn("pointer-events-none absolute top-0 z-10 rounded-lg border border-line-strong bg-panel px-3 py-2 text-xs shadow-pop")}
              style={{ left: `${((PAD.left + hover * slot + slot / 2) / W) * 100}%`, transform: `translateX(${hover > 16 ? "-105%" : "8px"})` }}
            >
              <p className="mb-1 font-medium text-ink">{hourLabel(data[hover].hour_start)} – {hourLabel(data[hover].hour_start + 3600)}</p>
              {SERIES.map((s) => (
                <p key={s.key} className="flex items-center justify-between gap-6 text-ink-2">
                  <span className="inline-flex items-center gap-1.5"><span className="size-2 rounded-[2px]" style={{ background: s.color }} />{s.label}</span>
                  <span className="text-ink">{data[hover][s.key]}</span>
                </p>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
