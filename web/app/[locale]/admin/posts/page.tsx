import { getTranslations, setRequestLocale } from "next-intl/server";
import { Panel } from "@/components/admin/ui";
import { Link } from "@/i18n/navigation";
import { adminList } from "@/lib/blog";
import { fmtTime } from "@/lib/format";

/** Danh sách bài (mọi trạng thái), lọc theo loại; nút viết bài mới. */
export default async function PostsAdmin({ params, searchParams }:
  { params: Promise<{ locale: string }>; searchParams: Promise<{ kind?: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const { kind } = await searchParams;
  const t = await getTranslations("posts");
  const tb = await getTranslations("blog");
  const all = await adminList();
  const rows = kind ? all.filter((p) => p.kind === kind) : all;
  const pill = (on: boolean) => `rounded-md border px-2.5 py-1 text-sm ${on ? "border-accent font-medium" : "border-line text-ink-2"}`;
  const fmt = (d: string | null) => (d ? fmtTime(d, locale, { day: "numeric", month: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }) : "—");
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">{t("title")}</h1>
          <p className="text-sm text-ink-2">{t("subtitle", { n: all.length, drafts: all.filter((p) => p.status === "draft").length })}</p>
        </div>
        <Link href="/admin/posts/new" className="rounded-lg px-4 py-2 font-medium text-white" style={{ background: "var(--series-1)" }}>+ {t("new")}</Link>
      </div>
      <div className="flex flex-wrap gap-2">
        <Link href="/admin/posts" className={pill(!kind)}>{tb("all")}</Link>
        {(["note", "weekly", "monthly", "event"] as const).map((k) => (
          <Link key={k} href={`/admin/posts?kind=${k}`} className={pill(kind === k)}>{tb(`kind.${k}`)} · {all.filter((p) => p.kind === k).length}</Link>
        ))}
      </div>
      <Panel title={t("list")}>
        {rows.length === 0 ? <p className="text-ink-2">{t("empty")}</p> : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-left text-ink-2">
                <tr><th className="py-1 font-normal">{t("titleCol")}</th><th className="font-normal">{t("kindCol")}</th><th className="font-normal">{t("status")}</th><th className="text-right font-normal">{t("publishedAt")}</th></tr>
              </thead>
              <tbody>
                {rows.map((p) => (
                  <tr key={p.id} className="border-t border-line">
                    <td className="py-2 pr-3">
                      <Link href={`/admin/posts/${p.id}`} className="font-medium hover:underline">{(locale === "en" ? p.title_en || p.title_vi : p.title_vi || p.title_en) || p.slug}</Link>
                      <div className="font-mono text-xs text-muted">/{p.slug}{p.auto && ` · ⚙ ${t(p.edited ? "autoEditedShort" : "autoShort")}`}</div>
                    </td>
                    <td className="pr-3 whitespace-nowrap text-ink-2">{tb(`kind.${p.kind}`)}</td>
                    <td className="pr-3">
                      <span className="rounded-full px-2 py-0.5 text-xs" style={{ background: p.status === "published" ? "color-mix(in srgb, var(--status-good) 18%, transparent)" : "var(--grid)" }}>
                        {p.status === "published" ? "● " : "○ "}{t(p.status)}
                      </span>
                    </td>
                    <td className="whitespace-nowrap text-right text-ink-2">{fmt(p.published_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
    </div>
  );
}
