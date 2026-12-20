// Dependency-free SVG charts. They only render real values passed in by the caller.

export function Sparkline({
  points,
  height = 64,
}: {
  points: { label: string; value: number }[];
  height?: number;
}) {
  if (points.length === 0) return null;
  const max = Math.max(...points.map((p) => p.value), 1);
  const w = 100;
  const step = points.length > 1 ? w / (points.length - 1) : w;
  const coords = points.map((p, i) => [i * step, height - 6 - (p.value / max) * (height - 14)] as const);
  const line = coords.map(([x, y]) => `${x.toFixed(2)},${y.toFixed(2)}`).join(" ");
  const area = `0,${height} ${line} ${w},${height}`;
  return (
    <svg viewBox={`0 0 ${w} ${height}`} preserveAspectRatio="none" className="h-16 w-full" role="img" aria-label="Orders per day">
      <defs>
        <linearGradient id="spark" x1="0" x2="0" y1="0" y2="1">
          <stop offset="0%" stopColor="#4f8cff" stopOpacity="0.45" />
          <stop offset="100%" stopColor="#4f8cff" stopOpacity="0" />
        </linearGradient>
      </defs>
      <polygon points={area} fill="url(#spark)" />
      <polyline points={line} fill="none" stroke="#4f8cff" strokeWidth="1.6" vectorEffect="non-scaling-stroke" />
      {coords.map(([x, y], i) => (
        <circle key={i} cx={x} cy={y} r="1.2" fill="#93c5fd" vectorEffect="non-scaling-stroke">
          <title>{`${points[i].label}: ${points[i].value}`}</title>
        </circle>
      ))}
    </svg>
  );
}

export function HBars({
  rows,
  format,
}: {
  rows: { label: string; value: number; color: string }[];
  format: (value: number) => string;
}) {
  const max = Math.max(...rows.map((r) => Math.abs(r.value)), 1);
  return (
    <ul className="space-y-3">
      {rows.map((row) => (
        <li key={row.label}>
          <div className="mb-1 flex justify-between text-xs">
            <span className="text-slate-300">{row.label}</span>
            <span className="num text-slate-400">{format(row.value)}</span>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-white/5">
            <div
              className="h-full rounded-full"
              style={{ width: `${(Math.abs(row.value) / max) * 100}%`, background: row.color }}
            />
          </div>
        </li>
      ))}
    </ul>
  );
}

export function SegmentBar({
  segments,
}: {
  segments: { label: string; value: number; color: string }[];
}) {
  const total = segments.reduce((sum, s) => sum + s.value, 0);
  if (total === 0) return <p className="text-sm text-slate-500">No order items yet.</p>;
  return (
    <div>
      <div className="flex h-3 overflow-hidden rounded-full bg-white/5">
        {segments
          .filter((s) => s.value > 0)
          .map((s) => (
            <div key={s.label} style={{ width: `${(s.value / total) * 100}%`, background: s.color }} title={`${s.label}: ${s.value}`} />
          ))}
      </div>
      <ul className="mt-3 grid grid-cols-2 gap-2 text-xs">
        {segments.map((s) => (
          <li key={s.label} className="flex items-center gap-2 text-slate-400">
            <span className="h-2 w-2 rounded-full" style={{ background: s.color }} />
            {s.label} <span className="num ml-auto text-slate-200">{s.value}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
