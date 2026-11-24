import type { ReactNode } from "react";
import { Link } from "@/i18n/navigation";

/** Khối giao diện dùng chung cho trang nội bộ: khung, ô chỉ số có đường xu hướng, danh sách có thanh tiến độ, dòng trạng thái. */

export function Panel({ title, action, children, className = "" }: { title: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`card overflow-hidden ${className}`}>
      <header className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
        <h2 className="font-medium">{title}</h2>
        {action && <div className="text-sm">{action}</div>}
      </header>
      <div className="p-4">{children}</div>
    </section>
  );
}

/** Đường xu hướng nhỏ (SVG, không trục). `zero` vẽ vạch 0 khi dữ liệu có cả âm và dương. */
export function Sparkline({ values, color = "var(--series-1)", w = 120, h = 36, zero = false }:
  { values: (number | null)[]; color?: string; w?: number; h?: number; zero?: boolean }) {
  const v = values.filter((x): x is number => x != null && Number.isFinite(x));
  if (v.length < 2) return <svg width={w} height={h} aria-hidden="true" />;
  let lo = Math.min(...v), hi = Math.max(...v);
  if (zero) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
  if (hi - lo < 1e-9) { hi += 1; lo -= 1; }
  const x = (i: number) => 2 + ((w - 4) * i) / (values.length - 1);
  const y = (n: number) => 3 + (h - 6) * (1 - (n - lo) / (hi - lo));
  const pts = values.map((n, i) => (n == null ? null : `${x(i)},${y(n)}`)).filter(Boolean).join(" ");
  const lastI = values.length - 1 - [...values].reverse().findIndex((n) => n != null);
  return (
    <svg width="100%" height={h} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" aria-hidden="true" className="block" style={{ maxWidth: w * 1.5 }}>
      {zero && lo < 0 && hi > 0 && <line x1={0} x2={w} y1={y(0)} y2={y(0)} stroke="var(--axis)" strokeDasharray="2 2" />}
      <polyline points={pts} fill="none" stroke={color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
      <line x1={x(lastI)} x2={x(lastI)} y1={y(values[lastI]!)} y2={y(values[lastI]!)} stroke={color} strokeWidth={6} strokeLinecap="round" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

/** Ô chỉ số: nhãn, giá trị lớn, thay đổi (mũi tên; `goodUp` = tăng là tốt), dòng phụ, đường xu hướng. */
export function Kpi({ label, value, delta, deltaText, goodUp = true, sub, spark, tone, href }:
  { label: string; value: string; delta?: number | null; deltaText?: string; goodUp?: boolean; sub?: string;
    spark?: (number | null)[]; tone?: "critical" | "serious"; href?: string }) {
  const good = delta == null || delta === 0 ? null : (delta > 0) === goodUp;
  const body = (
    <>
      <div className="flex items-center justify-between gap-2 text-sm text-ink-2">
        <span>{label}</span>{href && <span aria-hidden="true">→</span>}
      </div>
      <div className="mt-2 flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <div className="text-3xl font-semibold leading-none" style={tone ? { color: `var(--status-${tone})` } : undefined}>{value}</div>
        {delta != null && deltaText && (
          <div className="text-sm font-medium" style={{ color: good == null ? "var(--ink-2)" : good ? "var(--status-good)" : "var(--status-critical)" }}>
            {delta > 0 ? "▲" : delta < 0 ? "▼" : "•"} {deltaText}
          </div>
        )}
      </div>
      {sub && <div className="mt-1 text-xs text-muted">{sub}</div>}
      {spark && <div className="mt-3"><Sparkline values={spark} color={tone ? `var(--status-${tone})` : "var(--series-1)"} w={240} h={32} /></div>}
    </>
  );
  return href
    ? <Link href={href} className="card block p-4 transition-colors hover:border-[var(--series-1)]">{body}</Link>
    : <div className="card p-4">{body}</div>;
}

/** Danh sách có thanh ngang (0–1): tên, giá trị chữ, thanh; dưới ngưỡng `warnBelow` tô màu trạng thái và có ⚠. */
export function BarList({ rows, warnBelow }: { rows: { key: string; label: ReactNode; frac: number; text: string; sub?: string }[]; warnBelow?: number }) {
  return (
    <ul className="space-y-2.5">
      {rows.map((r) => {
        const warn = warnBelow != null && r.frac < warnBelow;
        return (
          <li key={r.key} className="grid grid-cols-[minmax(4.5rem,1fr)_auto_minmax(4rem,40%)] items-center gap-3 text-sm">
            <span className="truncate">{r.label}{r.sub && <span className="ml-1 text-xs text-muted">{r.sub}</span>}</span>
            <span className="text-right font-medium" style={warn ? { color: "var(--status-serious)" } : undefined}>{warn && "⚠ "}{r.text}</span>
            <span className="h-2 rounded-full" style={{ background: "var(--grid)" }}>
              <span className="block h-2 rounded-full" style={{ width: `${Math.max(0, Math.min(1, r.frac)) * 100}%`, background: warn ? "var(--status-serious)" : "var(--series-1)" }} />
            </span>
          </li>
        );
      })}
    </ul>
  );
}

const DOT = { critical: "var(--status-critical)", serious: "var(--status-serious)", warning: "var(--status-warning)", good: "var(--status-good)" } as const;
const GLYPH = { critical: "✕", serious: "!", warning: "!", good: "✓" } as const;
/** Dòng trạng thái có chấm màu và ký hiệu (không chỉ dựa vào màu). */
export function StatusRow({ level, title, hint, href }: { level: keyof typeof DOT; title: ReactNode; hint?: ReactNode; href?: string }) {
  const inner = (
    <div className="flex gap-3">
      <span className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full text-[11px] font-bold text-white" style={{ background: DOT[level] }} aria-hidden="true">{GLYPH[level]}</span>
      <div className="min-w-0">
        <div className="font-medium">{title}</div>
        {hint && <div className="text-sm text-ink-2">{hint}</div>}
      </div>
    </div>
  );
  return <li className="py-2.5">{href ? <Link href={href} className="block hover:opacity-80">{inner}</Link> : inner}</li>;
}
