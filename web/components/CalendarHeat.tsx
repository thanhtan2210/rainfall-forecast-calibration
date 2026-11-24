import { bin, SEQ } from "@/lib/format";

/** Lịch nhiệt mưa toàn đảo: mỗi hàng một năm, mỗi ô một ngày (thang xanh theo mm trung bình trạm). Ô trống = thiếu số liệu.
 *  Render phía server (SVG); rê chuột vào ô hiện ngày và lượng (<title>). */
export default function CalendarHeat({ days, breaks, locale, monthLabels }:
  { days: { day: string; mm: number }[]; breaks: number[]; locale: string; monthLabels: string[] }) {
  const years = [...new Set(days.map((d) => Number(d.day.slice(0, 4))))].sort();
  const C = 2.2, R = 14, L = 36, T = 16;
  const W = L + 366 * C + 4, H = T + years.length * R;
  const doy = (s: string) => {
    const d = new Date(s + "T00:00:00Z");
    return Math.floor((d.getTime() - Date.UTC(d.getUTCFullYear(), 0, 1)) / 86400000);
  };
  const nf = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 });
  const monthStart = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="calendar">
      {monthStart.map((m, k) => (
        <text key={k} x={L + m * C} y={10} fontSize={9} fill="var(--muted)">{monthLabels[k]}</text>
      ))}
      {years.map((y, r) => (
        <text key={y} x={L - 4} y={T + r * R + R * 0.7} fontSize={10} textAnchor="end" fill="var(--ink-2)">{y}</text>
      ))}
      {days.map((d) => {
        const r = years.indexOf(Number(d.day.slice(0, 4)));
        return (
          <rect key={d.day} x={L + doy(d.day) * C} y={T + r * R + 1} width={C} height={R - 3} fill={SEQ[bin(d.mm, breaks)]}>
            <title>{`${d.day}: ${nf.format(d.mm)} mm`}</title>
          </rect>
        );
      })}
    </svg>
  );
}
