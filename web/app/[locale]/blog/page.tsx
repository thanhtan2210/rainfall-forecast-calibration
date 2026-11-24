import { getTranslations, setRequestLocale } from "next-intl/server";
import PostCard from "@/components/PostCard";
import { Link } from "@/i18n/navigation";
import { countPublished, KINDS, listPublished } from "@/lib/blog";

export const revalidate = 300;
const PER = 12;

export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "blog" });
  return { title: t("title"), alternates: { types: { "application/rss+xml": `/api/rss?lang=${locale}` } } };
}

/** Danh sách bài đã đăng, lọc theo loại, phân trang. */
export default async function Blog({ params, searchParams }:
  { params: Promise<{ locale: string }>; searchParams: Promise<{ kind?: string; page?: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const sp = await searchParams;
  const kind = KINDS.includes(sp.kind as never) ? sp.kind : undefined;
  const page = Math.max(1, Number(sp.page) || 1);
  const t = await getTranslations("blog");
  const [posts, total] = await Promise.all([listPublished(locale, { kind, limit: PER, offset: (page - 1) * PER }), countPublished(kind)]);
  const pages = Math.max(1, Math.ceil(total / PER));
  const q = (o: { kind?: string; page?: number }) => {
    const s = new URLSearchParams();
    if (o.kind) s.set("kind", o.kind);
    if (o.page && o.page > 1) s.set("page", String(o.page));
    return `/blog${s.size ? `?${s}` : ""}`;
  };
  const pill = (on: boolean) => `rounded-full border px-3 py-1 text-sm ${on ? "border-accent bg-surface font-medium" : "border-line text-ink-2 hover:text-ink"}`;
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">{t("title")}</h1>
          <p className="text-ink-2">{t("subtitle")}</p>
        </div>
        <a href={`/api/rss?lang=${locale}`} className="text-sm text-accent hover:underline">RSS</a>
      </div>
      <nav className="flex flex-wrap gap-2" aria-label={t("filter")}>
        <Link href={q({})} className={pill(!kind)}>{t("all")}</Link>
        {KINDS.map((k) => <Link key={k} href={q({ kind: k })} className={pill(kind === k)}>{t(`kind.${k}`)}</Link>)}
      </nav>
      {posts.length === 0 ? <p className="card p-6 text-ink-2">{t("empty")}</p> : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {posts.map((p) => <PostCard key={p.id} post={p} locale={locale} />)}
        </div>
      )}
      {pages > 1 && (
        <div className="flex items-center justify-center gap-3 text-sm">
          {page > 1 ? <Link href={q({ kind, page: page - 1 })} className="text-accent hover:underline">← {t("newer")}</Link> : <span />}
          <span className="text-ink-2">{page} / {pages}</span>
          {page < pages ? <Link href={q({ kind, page: page + 1 })} className="text-accent hover:underline">{t("older")} →</Link> : <span />}
        </div>
      )}
    </div>
  );
}
