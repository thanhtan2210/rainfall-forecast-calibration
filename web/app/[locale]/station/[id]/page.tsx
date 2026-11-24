import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import Bars from "@/components/Bars";
import ForecastCards from "@/components/ForecastCards";
import { bin, fmtDay, fmtNum, fmtPct, PROB_BREAKS, SEQ } from "@/lib/format";
import { station, station5min, stationDaily, stationForecast, stationHourly, stationPast } from "@/lib/queries";

export const revalidate = 300;

export async function generateMetadata({ params }: { params: Promise<{ locale: string; id: string }> }) {
  const { locale, id } = await params;
  const s = await station(id.toUpperCase());
  return { title: s ? (await getTranslations({ locale, namespace: "station" }))("title", { name: s.station_name }) : id };
}

const secs = (d: string) => Math.floor(new Date(d).getTime() / 1000);

export default async function StationPage({ params }: { params: Promise<{ locale: string; id: string }> }) {
  const { locale, id: raw } = await params;
  setRequestLocale(locale);
  const id = raw.toUpperCase();
  const s = await station(id);
  if (!s) notFound();
  const t = await getTranslations("station");
  const tc = await getTranslations("common");
  const th = await getTranslations("history");
  const [m5, hr, fc, daily, past] = await Promise.all([station5min(id), stationHourly(id), stationForecast(id), stationDaily(id), stationPast(id)]);
  const today = m5.reduce((a, r) => a + (r.mm ?? 0), 0);
  const hits = past.filter((p) => p.p >= 0.5 && p.y === 1).length;
  const wet = past.filter((p) => p.y === 1).length;
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">{t("title", { name: s.station_name })}</h1>
        <p className="text-sm text-ink-2">
          {s.station_id} · {s.lat.toFixed(3)}, {s.lon.toFixed(3)}
          {s.cluster != null && <> · {tc("cluster", { n: s.cluster + 1 })}</>}
        </p>
      </div>

      <section className="card p-4">
        <div className="flex items-baseline justify-between">
          <h2 className="font-medium">{t("todayRain")}</h2>
          <span className="text-lg font-semibold">{fmtNum(today, locale)} mm</span>
        </div>
        {m5.length ? <Bars x={m5.map((r) => secs(r.t))} y={m5.map((r) => r.mm)} /> : <p className="text-ink-2">{tc("noData")}</p>}
      </section>

      <section className="card p-4">
        <h2 className="font-medium">{t("last48h")}</h2>
        {hr.length ? <Bars x={hr.map((r) => secs(r.h))} y={hr.map((r) => r.mm)} shifted /> : <p className="text-ink-2">{tc("noData")}</p>}
      </section>

      <section>
        <h2 className="mb-2 font-medium">{t("next7")}</h2>
        {fc.length ? (
          <ForecastCards days={fc.map((f) => ({ day: f.target_day_sgt, p1: f.p_ge_1, p10: f.p_ge_10, p25: f.p_ge_25, mm: f.pred_mm, low: f.confidence === "low" }))} />
        ) : <p className="text-ink-2">{tc("noData")}</p>}
      </section>

      <section className="card p-4">
        <h2 className="font-medium">{t("last30")}</h2>
        {daily.length ? (
          <Bars x={daily.map((d) => secs(d.day + "T00:00:00Z"))} y={daily.map((d) => (d.valid ? d.mm : null))} shifted daily height={160} />
        ) : <p className="text-ink-2">{tc("noData")}</p>}
      </section>

      <section className="card p-4">
        <h2 className="font-medium">{t("pastForecasts")}</h2>
        <p className="text-sm text-ink-2">{t("pastNote")}</p>
        {past.length === 0 ? <p className="text-ink-2">{tc("noData")}</p> : (
          <>
            <p className="mt-1 text-sm">{t("hit")}: {hits} / {wet}</p>
            <div className="mt-2 overflow-x-auto">
              <table className="text-sm">
                <thead className="text-left text-ink-2">
                  <tr><th className="pr-4 py-1">{th("date")}</th><th className="pr-4">{t("forecastP")}</th><th>{t("observed")}</th></tr>
                </thead>
                <tbody>
                  {[...past].reverse().map((p) => (
                    <tr key={p.day} className="border-t border-line">
                      <td className="pr-4 py-1 whitespace-nowrap">{fmtDay(p.day, locale)}</td>
                      <td className="pr-4 whitespace-nowrap">
                        <span className="mr-1 inline-block h-3 w-3 rounded" style={{ background: SEQ[bin(p.p, PROB_BREAKS)] }} />
                        {fmtPct(p.p, locale)}
                      </td>
                      <td className="whitespace-nowrap">{p.y === 1 ? "☂ " : ""}{fmtNum(p.obs, locale)} mm</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>
    </div>
  );
}
