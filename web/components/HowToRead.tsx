import { getTranslations } from "next-intl/server";

/** Ô "Đọc số liệu thế nào?" (thu gọn): giải thích xác suất, mm mưa, "mọi năm", hạn xa — dùng chung cho bài viết và trang Dự báo. */
export default async function HowToRead() {
  const t = await getTranslations("howto");
  const items = ["chance", "amount", "usual", "far", "station"] as const;
  return (
    <details className="card p-4 text-sm">
      <summary className="cursor-pointer font-medium">ⓘ {t("title")}</summary>
      <dl className="mt-3 space-y-2 text-ink-2">
        {items.map((k) => (
          <div key={k}>
            <dt className="font-medium text-ink">{t(`${k}.q`)}</dt>
            <dd>{t(`${k}.a`)}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}
