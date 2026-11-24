import { getTranslations, setRequestLocale } from "next-intl/server";
import ForecastMap from "@/components/ForecastMap";
import { fmtDay } from "@/lib/format";
import { forecastCurrent } from "@/lib/queries";

export const revalidate = 900;

export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  return { title: (await getTranslations({ locale, namespace: "forecast" }))("title") };
}

export default async function ForecastPage({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("forecast");
  const tc = await getTranslations("common");
  const rows = await forecastCurrent();
  return (
    <div className="space-y-3">
      <div>
        <h1 className="text-2xl font-semibold">{t("title")}</h1>
        <p className="text-ink-2">{t("subtitle")}</p>
        {rows[0] && (
          <p className="text-xs text-muted">
            {tc("issued", { time: fmtDay(rows[0].issue_date_sgt, locale, { day: "numeric", month: "numeric", year: "numeric" }) + " 08:00" })}
          </p>
        )}
      </div>
      {rows.length === 0 ? <p>{tc("noData")}</p> : <ForecastMap rows={rows} />}
      <p className="text-sm text-ink-2">ⓘ {t("how")}</p>
    </div>
  );
}
