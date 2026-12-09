import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import Bars from "@/components/Bars";
import ClimateTable from "@/components/ClimateTable";
import ForecastStrip, { DetailedForecast } from "@/components/ForecastStrip";
import { PinButton } from "@/components/MyStations";
import { Link } from "@/i18n/navigation";
import { bin, fmtDay, fmtNum, fmtPct, PROB_BREAKS, SEQ } from "@/lib/format";
import { todayStatus } from "@/lib/narrative";
import { alertsRecent, station, station5min, stationClimate, stationDaily, stationForecast, stationHourly, stationMonthToDate,
  stationPast } from "@/lib/queries";

export const revalidate = 300;

export async function generateMetadata({ params }: { params: Promise<{ locale: string; id: string }> }) {
  const { locale, id } = await params;
  const s = await station(id.toUpperCase());
  return { title: s ? (await getTranslations({ locale, namespace: "station" }))("title", { name: s.station_name }) : id };
}

const secs = (d: string) => Math.floor(new Date(d).getTime() / 1000);

const hm = (iso: string, locale: string) =>
  new Intl.DateTimeFormat(locale, { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Singapore" }).format(new Date(iso));

export default async function StationPage({ params, searchParams }:
  { params: Promise<{ locale: string; id: string }>; searchParams: Promise<{ tab?: string }> }) {
  const { locale, id: raw } = await params;
  const tab = (await searchParams).tab === "climate" ? "climate" : "forecast";
  setRequestLocale(locale);
  const id = raw.toUpperCase();
  const s = await station(id);
  if (!s) notFound();
  const t = await getTranslations("station");
  const tc = await getTranslations("common");
  const th = await getTranslations("history");
  const tn = await getTranslations("narr");
  const tcl = await getTranslations("climate");
  const tcsv = await getTranslations("csv");
  if (tab === "climate") {
    const [clim, mtd] = await Promise.all([stationClimate(id), stationMonthToDate(id)]);
    return (
      <div className="space-y-6">
        <Header s={s} tc={tc} t={t} tab={tab} tcl={tcl} />
        <section className="card p-4">
          <h2 className="mb-2 font-medium">{tcl("title")}</h2>
          {clim.length ? <ClimateTable rows={clim} mtd={mtd} /> : <p className="text-ink-2">{tc("noData")}</p>}
        </section>
      </div>
    );
  }
  const [m5, hr, fc, daily, past, alerts] = await Promise.all([station5min(id), stationHourly(id), stationForecast(id), stationDaily(id),
    stationPast(id), alertsRecent()]);
  const now = todayStatus(m5);
  const today = now.total;
  const act = alerts.filter((a) => a.active && a.station_id === id)
    .sort((a, b) => (a.level === b.level ? 0 : a.level === "very_heavy" ? -1 : 1))[0];
  const hazard = act ? { level: act.level, since: act.episode_start, mm: act.rain_mm } : null;
  const said = past.filter((p) => p.p >= 0.5).length;
  const hits = past.filter((p) => p.p >= 0.5 && p.y === 1).length;
  const wet = past.filter((p) => p.y === 1).length;
  return (
    <div className="space-y-6">
      <Header s={s} tc={tc} t={t} tab={tab} tcl={tcl} />

      <section>
        <h2 className="mb-2 font-medium">{t("next7")}</h2>
        {fc.length ? <ForecastStrip days={fc} hazard={hazard} /> : <p className="text-ink-2">{tc("noData")}</p>}
      </section>

      <section className="card p-4">
        <div className="flex items-baseline justify-between">
          <h2 className="font-medium">{t("todayRain")}</h2>
          <span className="text-lg font-semibold">{fmtNum(today, locale)} mm</span>
        </div>
        <p className="mb-1 text-sm text-ink-2">
          {now.kind === "raining" && tn("today.raining", { start: hm(now.ep.start, locale), mm: fmtNum(now.ep.mm, locale) })}
          {now.kind === "stopped" && tn("today.stopped", { start: hm(now.ep.start, locale), end: hm(now.ep.end, locale), mm: fmtNum(now.ep.mm, locale) })}
          {now.kind === "dry" && tn("today.dry")}
          {now.kind === "nodata" && tn("today.nodata")}
          {now.eps.length > 1 && <> {tn("today.episodes", { n: now.eps.length, mm: fmtNum(today, locale) })}</>}
        </p>
        {today > 0 && <Bars x={m5.map((r) => secs(r.t))} y={m5.map((r) => r.mm)} />}
      </section>

      <section className="card p-4">
        <h2 className="font-medium">{t("last48h")}</h2>
        {!hr.length ? <p className="text-sm text-ink-2">{tc("noData")}</p>
          : hr.some((r) => (r.mm ?? 0) > 0) ? <Bars x={hr.map((r) => secs(r.h))} y={hr.map((r) => r.mm)} shifted />
          : <p className="text-sm text-ink-2">{t("dry48")}</p>}
      </section>

      {fc.length > 0 && (
        <section className="card p-4">
          <h2 className="font-medium">{tn("detailed")}</h2>
          <DetailedForecast days={fc} />
        </section>
      )}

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
            <p className="mt-1 text-sm">{t("pastSummary", { n: past.length, wet, said, hit: hits })}</p>
            <details className="mt-2">
            <summary className="cursor-pointer text-sm text-accent">{t("pastShow")}</summary>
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
            </details>
          </>
        )}
      </section>

      <section className="text-sm text-ink-2">
        <span className="mr-2 font-medium text-ink">⤓ {tcsv("title")}:</span>
        <a download href={`/api/csv?type=daily&station=${id}`} className="mr-3 text-accent hover:underline">{tcsv("daily")}</a>
        <a download href={`/api/csv?type=5min&station=${id}`} className="text-accent hover:underline">{tcsv("m5")}</a>
      </section>
    </div>
  );
}

type T = Awaited<ReturnType<typeof getTranslations>>;
function Header({ s, t, tc, tcl, tab }: { s: { station_id: string; station_name: string; lat: number; lon: number; cluster: number | null };
  t: T; tc: T; tcl: T; tab: string }) {
  const pill = (on: boolean) => `rounded-md border px-3 py-1 text-sm ${on ? "border-accent font-medium" : "border-line text-ink-2 hover:text-ink"}`;
  return (
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-2xl font-semibold">{t("title", { name: s.station_name })}</h1>
        <p className="text-sm text-ink-2">
          {s.station_id} · {s.lat.toFixed(3)}, {s.lon.toFixed(3)}
          {s.cluster != null && <> · {tc("cluster", { n: s.cluster + 1 })}</>}
        </p>
      </div>
      <nav className="flex flex-wrap gap-1">
        <PinButton id={s.station_id} />
        <Link href={`/station/${s.station_id}`} className={pill(tab === "forecast")}>{t("next7")}</Link>
        <Link href={`/station/${s.station_id}?tab=climate`} className={pill(tab === "climate")}>{tcl("title")}</Link>
      </nav>
    </div>
  );
}
