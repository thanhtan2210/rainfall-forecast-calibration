/** Mưa theo tháng (SVG, render phía server): cột = năm chọn, vạch ngang = trung bình nhiều năm cùng tháng.
 *  Hai chuỗi → có chú giải; rê chuột vào cột hiện giá trị (<title>). Một trục y (mm). */
export default function MonthlyChart({ months, year, avg, labels, locale }:
  { months: string[]; year: (number | null)[]; avg: (number | null)[]; labels: { year: string; avg: string }; locale: string }) {
  const W = 720, H = 240, L = 44, B = 24, T = 10;
  const raw = Math.max(50, ...year.map((v) => v ?? 0), ...avg.map((v) => v ?? 0)) * 1.05;
  const stepV = [25, 50, 100, 200, 250, 500, 1000].find((st) => raw / st <= 5) ?? 1000;   // bước tròn, ≤ 5 vạch
  const max = Math.ceil(raw / stepV) * stepV;
  const step = (W - L) / 12, bw = Math.min(28, step * 0.55);
  const y = (v: number) => T + (H - T - B) * (1 - v / max);
  const ticks = Array.from({ length: max / stepV + 1 }, (_, i) => i * stepV);
  const nf = new Intl.NumberFormat(locale, { maximumFractionDigits: 0 });
  return (
    <figure className="w-full">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={`${labels.year} / ${labels.avg}`}>
        {ticks.map((v) => (
          <g key={v}>
            <line x1={L} x2={W} y1={y(v)} y2={y(v)} stroke="var(--grid)" strokeWidth={1} />
            <text x={L - 6} y={y(v) + 4} textAnchor="end" fontSize={11} fill="var(--muted)">{nf.format(v)}</text>
          </g>
        ))}
        {months.map((m, i) => {
          const cx = L + step * i + step / 2;
          const v = year[i], a = avg[i];
          return (
            <g key={m}>
              {v != null && (
                <path d={`M${cx - bw / 2},${y(0)} V${y(v) + 4} q0,-4 4,-4 h${bw - 8} q4,0 4,4 V${y(0)} Z`} fill="var(--series-1)">
                  <title>{`${m} · ${labels.year}: ${nf.format(v)} mm${a != null ? ` · ${labels.avg}: ${nf.format(a)} mm` : ""}`}</title>
                </path>
              )}
              {a != null && <line x1={cx - bw / 2 - 4} x2={cx + bw / 2 + 4} y1={y(a)} y2={y(a)} stroke="var(--ink)" strokeWidth={2} />}
              <text x={cx} y={H - 6} textAnchor="middle" fontSize={11} fill="var(--ink-2)">{m}</text>
            </g>
          );
        })}
        <line x1={L} x2={W} y1={y(0)} y2={y(0)} stroke="var(--axis)" strokeWidth={1} />
      </svg>
      <figcaption className="mt-1 flex gap-4 text-xs text-ink-2">
        <span className="inline-flex items-center gap-1"><span className="inline-block h-3 w-3 rounded-sm" style={{ background: "var(--series-1)" }} />{labels.year}</span>
        <span className="inline-flex items-center gap-1"><span className="inline-block h-0.5 w-4" style={{ background: "var(--ink)" }} />{labels.avg}</span>
        <span>mm</span>
      </figcaption>
    </figure>
  );
}
