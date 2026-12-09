import type { State } from "@/lib/story";

/** Biểu tượng thời tiết nét mảnh (SVG tự vẽ): nắng / trăng, mây, giọt mưa, sét. Màu theo loại: nắng vàng, mây xanh xám, mưa xanh dương.
 *  Trang trí — luôn có chữ đi kèm. */
export default function WeatherIcon({ state, size = 88, night = false, stroke = 2.4 }:
  { state: State; size?: number; night?: boolean; stroke?: number }) {
  const sw = stroke * (24 / 24);
  const sun = "var(--icon-sun)", cloud = "var(--icon-cloud)", rain = "var(--icon-rain)", bolt = "var(--icon-bolt)";
  const common = { fill: "none", strokeWidth: sw, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
  const Sun = ({ cx, cy, r }: { cx: number; cy: number; r: number }) => (
    <g {...common} stroke={sun}>
      <circle cx={cx} cy={cy} r={r} />
      {Array.from({ length: 8 }, (_, i) => {
        const a = (i * Math.PI) / 4;
        return <line key={i} x1={cx + (r + 2.2) * Math.cos(a)} y1={cy + (r + 2.2) * Math.sin(a)} x2={cx + (r + 4.4) * Math.cos(a)} y2={cy + (r + 4.4) * Math.sin(a)} />;
      })}
    </g>
  );
  const Moon = ({ cx, cy, r }: { cx: number; cy: number; r: number }) => (
    <path {...common} stroke={sun} d={`M${cx + r * 0.3} ${cy - r} a${r} ${r} 0 1 0 ${r * 0.7} ${r * 1.45} a${r * 0.8} ${r * 0.8} 0 0 1 ${-r * 0.7} ${-r * 1.45}z`} />
  );
  const Cloud = () => <path {...common} stroke={cloud} d="M7 18h10.5a3.8 3.8 0 0 0 .4-7.6A5.5 5.5 0 0 0 7.3 9.6 4.2 4.2 0 0 0 7 18z" />;
  const drops = (n: number) => (
    <g {...common} stroke={rain}>
      {Array.from({ length: n }, (_, i) => <line key={i} x1={9 + i * 3.4} y1={20} x2={8 + i * 3.4} y2={22.6} />)}
    </g>
  );
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" className="shrink-0">
      {state === "dry" && (night ? <Moon cx={12} cy={12} r={6.5} /> : <Sun cx={12} cy={12} r={4.2} />)}
      {state === "showers" && (
        <g transform="translate(0 -1.5)">
          {night ? <Moon cx={16} cy={7} r={3.6} /> : <Sun cx={16.5} cy={7.2} r={2.6} />}
          <path d="M7 18h10.5a3.8 3.8 0 0 0 .4-7.6A5.5 5.5 0 0 0 7.3 9.6 4.2 4.2 0 0 0 7 18z" fill="var(--icon-cloud-fill)" />
          <Cloud />{drops(2)}
        </g>
      )}
      {state === "rain" && <g transform="translate(0 -2)"><Cloud />{drops(4)}</g>}
      {state === "storm" && (
        <g transform="translate(0 -2)">
          <Cloud />{drops(3)}
          <path d="M12.6 15.2l-2 3.4h2.4l-1.4 3.4" fill="none" stroke={bolt} strokeWidth={sw} strokeLinecap="round" strokeLinejoin="round" />
        </g>
      )}
    </svg>
  );
}
