import { getTranslations, setRequestLocale } from "next-intl/server";
import ForecastMap from "@/components/ForecastMap";
import ForecastStrip, { DetailedForecast } from "@/components/ForecastStrip";
import { fmtDay } from "@/lib/format";
import { alertsRecent, forecastCurrent, islandForecast } from "@/lib/queries";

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
  const tn = await getTranslations("narr");
  const [rows, island, alerts] = await Promise.all([forecastCurrent(), islandForecast(), alertsRecent()]);
  const act = alerts.filter((a) => a.active).sort((a, b) => (a.level === b.level ? b.rain_mm - a.rain_mm : a.level === "very_heavy" ? -1 : 1))[0];
  const days = island.map((d) => ({ ...d, confidence: d.low_confidence ? "low" : "ok" }));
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
      {days.length > 0 && <ForecastStrip days={days} hazard={act ? { level: act.level, since: act.episode_start, mm: act.rain_mm } : null} />}
      {rows.length === 0 ? <p>{tc("noData")}</p> : <ForecastMap rows={rows} />}
      {days.length > 0 && (
        <section className="card p-4">
          <h2 className="font-medium">{tn("detailed")} · {t("island")}</h2>
          <DetailedForecast days={days} />
        </section>
      )}
      <p className="text-sm text-ink-2">ⓘ {t("how")}</p>
    </div>
  );
}
