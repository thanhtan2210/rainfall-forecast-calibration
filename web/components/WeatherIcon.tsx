import type { State } from "@/lib/story";

/** Biểu tượng thời tiết vẽ tay (SVG, không phụ thuộc bộ icon ngoài): khô / mưa rào / mưa / giông. Trang trí — kèm chữ bên cạnh. */
export default function WeatherIcon({ state, size = 88 }: { state: State; size?: number }) {
  const cloud = (
    <path d="M22 58h40a14 14 0 0 0 0-28 20 20 0 0 0-38-4 13 13 0 0 0-2 32z" fill="var(--surface)" stroke="var(--ink-2)" strokeWidth={3} strokeLinejoin="round" />
  );
  const drops = (n: number) =>
    Array.from({ length: n }, (_, i) => (
      <line key={i} x1={28 + i * 12} y1={66} x2={24 + i * 12} y2={78} stroke="var(--series-1)" strokeWidth={4} strokeLinecap="round" />
    ));
  return (
    <svg width={size} height={size} viewBox="0 0 88 88" aria-hidden="true">
      {state === "dry" && (
        <g>
          <circle cx={44} cy={44} r={16} fill="var(--series-4)" />
          {Array.from({ length: 8 }, (_, i) => {
            const a = (i * Math.PI) / 4;
            return <line key={i} x1={44 + 23 * Math.cos(a)} y1={44 + 23 * Math.sin(a)} x2={44 + 31 * Math.cos(a)} y2={44 + 31 * Math.sin(a)}
              stroke="var(--series-4)" strokeWidth={4} strokeLinecap="round" />;
          })}
        </g>
      )}
      {state === "showers" && (<g><circle cx={60} cy={24} r={11} fill="var(--series-4)" />{cloud}{drops(2)}</g>)}
      {state === "rain" && (<g>{cloud}{drops(4)}</g>)}
      {state === "storm" && (
        <g>{cloud}{drops(3)}<path d="M46 56l-8 14h8l-5 12 14-17h-8l5-9z" fill="var(--status-warning)" stroke="var(--ink)" strokeWidth={1} /></g>
      )}
    </svg>
  );
}
