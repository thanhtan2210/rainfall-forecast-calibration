import { getTranslations } from "next-intl/server";
import { Link } from "@/i18n/navigation";
import type { PostCard as Card } from "@/lib/blog";
import { fmtTime } from "@/lib/format";

// màu bìa theo loại bài (gradient + nhãn), không phải dữ liệu
const COVER: Record<string, [string, string]> = {
  weekly: ["#2a78d6", "#7cc0cf"], monthly: ["#2c4f7c", "#5f8789"], event: ["#3b2f63", "#d03b3b"], note: ["#1baf7a", "#b9d3ee"],
  outlook: ["#0e7490", "#38bdf8"],
};

// bài viết tay không có số liệu: chọn bảng màu + họa tiết theo slug để các bìa không giống hệt nhau
const NOTE_PALETTES: [string, string][] = [["#1baf7a", "#b9d3ee"], ["#2a78d6", "#a7f3d0"], ["#7c3aed", "#93c5fd"], ["#0f766e", "#fde68a"]];
function seeded(str: string) {
  let h = 2166136261;
  for (const c of str) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
  return () => ((h = Math.imul(h ^ (h >>> 15), 2246822507) >>> 0) % 1000) / 1000;
}

/** Ảnh bìa: gradient theo loại + cột số liệu (mưa theo ngày / giờ, hoặc xác suất 7 ngày của nhận định);
 *  bài không có số liệu thì vẽ vệt mưa ngẫu nhiên theo slug. */
function Cover({ kind, data, slug }: { kind: string; data: Card["data"]; slug: string }) {
  const rnd = seeded(slug);
  const [a, b] = kind === "note" ? NOTE_PALETTES[Math.floor(rnd() * NOTE_PALETTES.length)] : COVER[kind] ?? COVER.note;
  const series = ((data?.daily ?? data?.hourly) as { mm: number }[] | undefined)?.map((d) => d.mm)
    ?? (data?.outlook as { p1: number }[] | undefined)?.map((d) => d.p1) ?? [];
  const max = Math.max(data?.outlook ? 1 : 0, ...series, 1e-9);
  const W = 320, H = 120, bw = series.length ? W / series.length : 0;
  const id = `cv-${slug.replace(/[^a-z0-9-]/gi, "")}`;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-28 w-full" preserveAspectRatio="none" aria-hidden="true">
      <defs><linearGradient id={id} x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor={a} /><stop offset="1" stopColor={b} /></linearGradient></defs>
      <rect width={W} height={H} fill={`url(#${id})`} />
      {series.map((v, i) => (
        <rect key={i} x={i * bw + bw * 0.18} width={bw * 0.64} y={H - 8 - (H - 28) * (v / max)} height={(H - 28) * (v / max)} rx={2} fill="#fff" opacity={0.55} />
      ))}
      {!series.length && (
        <g stroke="#fff" strokeLinecap="round">
          {Array.from({ length: 22 }, (_, i) => {
            const x = rnd() * W, y = rnd() * (H - 30), len = 10 + rnd() * 18;
            return <line key={i} x1={x + 6} y1={y} x2={x} y2={y + len} strokeWidth={1 + rnd() * 2} opacity={0.2 + rnd() * 0.35} />;
          })}
        </g>
      )}
    </svg>
  );
}

export default async function PostCard({ post, locale }: { post: Card; locale: string }) {
  const t = await getTranslations("blog");
  return (
    <Link href={`/blog/${post.slug}`} className="card group block overflow-hidden transition-transform hover:-translate-y-0.5">
      <Cover kind={post.kind} data={post.data} slug={post.slug} />
      <div className="space-y-1.5 p-4">
        <div className="flex items-center gap-2 text-xs text-ink-2">
          <span className="rounded-full px-2 py-0.5 font-medium" style={{ background: "color-mix(in srgb, var(--series-1) 14%, transparent)" }}>{t(`kind.${post.kind}`)}</span>
          {post.published_at && <time dateTime={post.published_at}>{fmtTime(post.published_at, locale, { day: "numeric", month: "numeric", year: "numeric" })}</time>}
        </div>
        <h3 className="font-semibold leading-snug group-hover:underline">{post.title}</h3>
        {post.summary && <p className="line-clamp-3 text-sm text-ink-2">{post.summary}</p>}
      </div>
    </Link>
  );
}
