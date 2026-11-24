import { getTranslations, setRequestLocale } from "next-intl/server";
import PostEditor from "@/components/admin/PostEditor";
import { Link } from "@/i18n/navigation";

export default async function NewPost({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("posts");
  return (
    <div className="space-y-4">
      <div>
        <Link href="/admin/posts" className="text-sm text-accent hover:underline">← {t("title")}</Link>
        <h1 className="text-2xl font-semibold">{t("new")}</h1>
      </div>
      <PostEditor locale={locale} post={{ slug: "", kind: "note", status: "draft", tags: [], published_at: null,
        title_vi: "", title_en: "", summary_vi: "", summary_en: "", body_vi: "", body_en: "" }} />
    </div>
  );
}
