import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import PostEditor from "@/components/admin/PostEditor";
import { Link } from "@/i18n/navigation";
import { adminGet } from "@/lib/blog";

export default async function EditPost({ params, searchParams }:
  { params: Promise<{ locale: string; id: string }>; searchParams: Promise<{ saved?: string }> }) {
  const { locale, id } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("posts");
  const post = await adminGet(Number(id));
  if (!post) notFound();
  const { saved } = await searchParams;
  return (
    <div className="space-y-4">
      <div>
        <Link href="/admin/posts" className="text-sm text-accent hover:underline">← {t("title")}</Link>
        <h1 className="text-2xl font-semibold">{t("edit")}</h1>
        {saved && <p className="text-sm" style={{ color: "var(--status-good)" }}>✓ {t("created")}</p>}
      </div>
      <PostEditor locale={locale} post={post} />
    </div>
  );
}
