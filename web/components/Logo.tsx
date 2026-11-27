/** Rainline: bốn vệt mưa rơi xuống và hóa thành các tòa nhà của đường chân trời, dưới là mặt nước vịnh. */
export const MARK_PATHS = [
  // [x, đầu vệt mưa, cuối vệt mưa, đỉnh tòa nhà]
  [9, 6, 9, 14],
  [14, 3.5, 6.5, 10],
  [19, 7, 10, 13.5],
  [24, 9.5, 12, 17],
] as const;

export function LogoMark({ size = 28, className = "" }: { size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" className={className} aria-hidden="true">
      <defs>
        <linearGradient id="rl-bg" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#38bdf8" />
          <stop offset="1" stopColor="#1d4ed8" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="8" fill="url(#rl-bg)" />
      <g stroke="#fff" strokeLinecap="round" fill="none">
        {MARK_PATHS.map(([x, a, b, top]) => (
          <g key={x}>
            <line x1={x} y1={a} x2={x} y2={b} strokeWidth="2.6" opacity="0.75" />
            <line x1={x} y1={top} x2={x} y2={25} strokeWidth="3.4" />
          </g>
        ))}
        <line x1="5.5" y1="28" x2="26.5" y2="28" strokeWidth="1.4" opacity="0.6" />
      </g>
    </svg>
  );
}

export default function Logo({ tagline }: { tagline?: string }) {
  return (
    <span className="flex items-center gap-2">
      <LogoMark />
      <span className="leading-none">
        <span className="block text-[1.05rem] font-bold tracking-tight text-ink">
          Rain<span style={{ color: "var(--series-1)" }}>line</span>
        </span>
        {tagline && <span className="hidden text-[0.68rem] text-muted sm:block">{tagline}</span>}
      </span>
    </span>
  );
}
