import { getTranslations } from "next-intl/server";
import { Link } from "@/i18n/navigation";

export const dynamic = "force-dynamic"; // trang nội bộ: luôn đọc số liệu mới, không cache

/** Khung trang nội bộ (/admin/*, Basic Auth ở middleware.ts). */
export default async function AdminLayout({ children }: { children: React.ReactNode }) {
  const t = await getTranslations("admin");
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline gap-3">
        <h1 className="text-2xl font-semibold">{t("title")}</h1>
        {(["ops", "models", "data"] as const).map((p) => (
          <Link key={p} href={`/admin/${p}`} className="text-sm text-accent hover:underline">{t(p)}</Link>
        ))}
      </div>
      {children}
    </div>
  );
}
