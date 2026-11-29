import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import HowToRead from "@/components/HowToRead";
import Markdown from "@/components/Markdown";
import PostCharts from "@/components/PostCharts";
import { Link } from "@/i18n/navigation";
import { getPublished, neighbours } from "@/lib/blog";
import { fmtTime } from "@/lib/format";

export const revalidate = 300;

const text = (p: { [k: string]: unknown }, field: string, locale: string) => {
  const l = locale === "en" ? "en" : "vi", o = l === "en" ? "vi" : "en";
  return { v: String(p[`${field}_${l}`] || p[`${field}_${o}`] || ""), fallback: !p[`${field}_${l}`] && !!p[`${field}_${o}`] };
};

export async function generateMetadata({ params }: { params: Promise<{ locale: string; slug: string }> }) {
  const { locale, slug } = await params;
  const p = await getPublished(slug);
  if (!p) return {};
  return { title: text(p, "title", locale).v, description: text(p, "summary", locale).v };
}

/** Một bài: tiêu đề, ngày, nhãn, tóm tắt, biểu đồ (bài tự động), nội dung Markdown, bài trước / sau. */
export default async function PostPage({ params }: { params: Promise<{ locale: string; slug: string }> }) {
  const { locale, slug } = await params;
  setRequestLocale(locale);
  const p = await getPublished(slug);
  if (!p) notFound();
  const t = await getTranslations("blog");
  const nb = await neighbours(locale, p.published_at!, p.kind);
  const title = text(p, "title", locale), summary = text(p, "summary", locale), body = text(p, "body", locale);
  return (
    <article className="mx-auto max-w-3xl space-y-5">
      <header className="space-y-2">
        <Link href={`/blog?kind=${p.kind}`} className="text-sm text-accent hover:underline">← {t(`kind.${p.kind}`)}</Link>
        <h1 className="text-3xl font-semibold leading-tight">{title.v}</h1>
        <div className="flex flex-wrap items-center gap-2 text-sm text-ink-2">
          <time dateTime={p.published_at!}>{fmtTime(p.published_at!, locale, { weekday: "long", day: "numeric", month: "numeric", year: "numeric" })}</time>
          {p.auto && <span>· {t("autoBadge")}</span>}
          {p.tags.filter((x) => !["weekly", "monthly", "event"].includes(x)).map((x) => (
            <span key={x} className="rounded-full border border-line px-2 py-0.5 text-xs">#{x}</span>
          ))}
        </div>
        {(title.fallback || body.fallback) && <p className="text-xs text-muted">{t("fallback")}</p>}
        {summary.v && (
          <aside className="rounded-xl border-l-4 border-[var(--series-1)] bg-surface p-4">
            <div className="text-xs font-semibold uppercase tracking-wide text-accent">{t("tldr")}</div>
            <p className="mt-1 text-lg leading-snug">{summary.v}</p>
          </aside>
        )}
      </header>
      <PostCharts kind={p.kind} data={p.data as never} locale={locale} slug={p.slug} />
      {body.v && <div className="card p-5 sm:p-6"><Markdown>{body.v}</Markdown></div>}
      {p.kind !== "note" && <HowToRead />}
      {p.auto && <p className="text-xs text-muted">{t("autoNote")}</p>}
      <nav className="grid gap-3 sm:grid-cols-2">
        {(["prev", "next"] as const).map((d) => {
          const n = nb.find((x) => x.dir === d);
          return n ? (
            <Link key={d} href={`/blog/${n.slug}`} className={`card block p-4 hover:border-[var(--series-1)] ${d === "next" ? "sm:text-right" : ""}`}>
              <div className="text-xs text-ink-2">{d === "prev" ? `← ${t("older")}` : `${t("newer")} →`}</div>
              <div className="font-medium">{n.title}</div>
            </Link>
          ) : <span key={d} />;
        })}
      </nav>
    </article>
  );
}
