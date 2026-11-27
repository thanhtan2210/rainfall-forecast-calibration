import { getTranslations } from "next-intl/server";
import { Link } from "@/i18n/navigation";
import type { PostCard as Card } from "@/lib/blog";
import { fmtTime } from "@/lib/format";

// màu bìa theo loại bài (gradient + nhãn), không phải dữ liệu
const COVER: Record<string, [string, string]> = {
  weekly: ["#2a78d6", "#7cc0cf"], monthly: ["#2c4f7c", "#5f8789"], event: ["#3b2f63", "#d03b3b"], note: ["#1baf7a", "#b9d3ee"],
  outlook: ["#0e7490", "#38bdf8"],
};

/** Ảnh bìa: gradient theo loại + đường mưa thu nhỏ (cột) nếu bài có số liệu theo ngày / giờ. */
function Cover({ kind, data }: { kind: string; data: Card["data"] }) {
  const [a, b] = COVER[kind] ?? COVER.note;
  const series = ((data?.daily ?? data?.hourly) as { mm: number }[] | undefined)?.map((d) => d.mm) ?? [];
  const max = Math.max(1, ...series);
  const W = 320, H = 120, bw = series.length ? W / series.length : 0;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-28 w-full" preserveAspectRatio="none" aria-hidden="true">
      <defs><linearGradient id={`cv-${kind}`} x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor={a} /><stop offset="1" stopColor={b} /></linearGradient></defs>
      <rect width={W} height={H} fill={`url(#cv-${kind})`} />
      {series.map((v, i) => (
        <rect key={i} x={i * bw + bw * 0.18} width={bw * 0.64} y={H - 8 - (H - 28) * (v / max)} height={(H - 28) * (v / max)} rx={2} fill="#fff" opacity={0.55} />
      ))}
      {!series.length && (
        <g stroke="#fff" strokeWidth={2} opacity={0.35} strokeLinecap="round">
          {Array.from({ length: 14 }, (_, i) => <line key={i} x1={20 + i * 22} y1={30 + (i % 3) * 18} x2={14 + i * 22} y2={48 + (i % 3) * 18} />)}
        </g>
      )}
    </svg>
  );
}

export default async function PostCard({ post, locale }: { post: Card; locale: string }) {
  const t = await getTranslations("blog");
  return (
    <Link href={`/blog/${post.slug}`} className="card group block overflow-hidden transition-transform hover:-translate-y-0.5">
      <Cover kind={post.kind} data={post.data} />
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
