import { getTranslations, setRequestLocale } from "next-intl/server";
import ForecastMap from "@/components/ForecastMap";
import ForecastStrip, { DetailedForecast } from "@/components/ForecastStrip";
import HowToRead from "@/components/HowToRead";
import { Link } from "@/i18n/navigation";
import { bin, fmtDay, fmtPct, PROB_BREAKS, SEQ } from "@/lib/format";
import { latestOutlook } from "@/lib/blog";
import { alertsRecent, forecastCurrent, islandForecast, regionForecast } from "@/lib/queries";
import RegionTable from "@/components/RegionTable";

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
  const tcsv = await getTranslations("csv");
  const [rows, island, alerts, ol, regions] = await Promise.all([forecastCurrent(), islandForecast(), alertsRecent(), latestOutlook(locale), regionForecast()]);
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
      {ol && (
        <Link href={`/blog/${ol.slug}`} className="card block p-4 hover:border-accent">
          <div className="text-xs font-semibold uppercase tracking-wide text-accent">{t("outlook")} →</div>
          <div className="mt-1 font-medium">{ol.title}</div>
          <p className="text-sm text-ink-2">{ol.summary}</p>
        </Link>
      )}
      {rows.length === 0 ? <p>{tc("noData")}</p> : <ForecastMap rows={rows} />}
      {days.length > 0 && (
        <section className="card p-4">
          <h2 className="font-medium">{tn("detailed")} · {t("island")}</h2>
          <DetailedForecast days={days} />
        </section>
      )}
      {regions.length > 0 && <RegionTable rows={regions} />}
      <HowToRead />
      {rows.length > 0 && (() => {
        const dayList = [...new Set(rows.map((r) => r.target_day_sgt))].sort();
        const byStation = new Map<string, { name: string; p: Record<string, number> }>();
        for (const r of rows) {
          const e = byStation.get(r.station_id) ?? { name: r.station_name, p: {} };
          e.p[r.target_day_sgt] = r.p_ge_1;
          byStation.set(r.station_id, e);
        }
        return (
          <details className="card p-4">
            <summary className="cursor-pointer font-medium">▦ {tcsv("table")} · {tc("probability")} {tc("ge1")}</summary>
            <div className="mt-3 max-h-[32rem] overflow-auto">
              <table className="text-sm">
                <thead className="sticky top-0 bg-surface text-left text-ink-2">
                  <tr><th className="py-1 pr-3">{tc("station")}</th>
                    {dayList.map((d) => <th key={d} className="px-2 text-center">{fmtDay(d, locale, { weekday: "short", day: "numeric", month: "numeric" })}</th>)}</tr>
                </thead>
                <tbody>
                  {[...byStation.entries()].sort((a, b) => a[1].name.localeCompare(b[1].name)).map(([id, e]) => (
                    <tr key={id} className="border-t border-line">
                      <td className="py-1 pr-3 whitespace-nowrap"><Link href={`/station/${id}`} className="hover:underline">{e.name}</Link></td>
                      {dayList.map((d) => (
                        <td key={d} className="px-2 text-center whitespace-nowrap">
                          {e.p[d] == null ? "–" : <><span className="mr-1 inline-block h-2.5 w-2.5 rounded-sm" style={{ background: SEQ[bin(e.p[d], PROB_BREAKS)] }} />{fmtPct(e.p[d], locale)}</>}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        );
      })()}
      <p className="text-sm text-ink-2">
        ⤓ <a download href="/api/csv?type=forecast" className="text-accent hover:underline">{tcsv("title")}: {tcsv("forecast")}</a>
      </p>
      <p className="text-sm text-ink-2">ⓘ {t("how")}</p>
    </div>
  );
}
