import { getTranslations, setRequestLocale } from "next-intl/server";
import Bars from "@/components/Bars";
import ForecastCards from "@/components/ForecastCards";
import LiveMap from "@/components/LiveMap";
import ReplayMap from "@/components/ReplayMap";
import StationSearch from "@/components/StationSearch";
import WeatherIcon from "@/components/WeatherIcon";
import { Link } from "@/i18n/navigation";
import { fmtDay, fmtNum, fmtPct, fmtShiftedHour, fmtTime } from "@/lib/format";
import { alertsRecent, islandDays, islandForecast, islandHourly24, latest, stations } from "@/lib/queries";
import { heroState, monthToDate, regionsRaining, yearRecords } from "@/lib/story";

export const revalidate = 60;

// nền nhẹ theo trạng thái (token màu; chữ luôn dùng màu chữ, không dùng màu nền)
const TINT = {
  dry: "color-mix(in srgb, var(--series-4) 10%, var(--surface))",
  showers: "color-mix(in srgb, var(--series-1) 8%, var(--surface))",
  rain: "color-mix(in srgb, var(--series-1) 16%, var(--surface))",
  storm: "color-mix(in srgb, var(--status-critical) 12%, var(--surface))",
} as const;

export default async function Home({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("home");
  const tc = await getTranslations("common");
  const ts = await getTranslations("story");
  const [rows, fc, alerts, st, hourly, days] = await Promise.all([
    latest(), islandForecast(), alertsRecent(), stations(), islandHourly24(), islandDays()]);
  const live = rows.filter((r) => !r.stale);
  const raining = live.filter((r) => r.rain_1h > 0).length;
  const frac = live.length ? raining / live.length : 0;
  const active = alerts.filter((a) => a.active);
  const state = heroState(frac, active.length);
  const regions = regionsRaining(live);
  const wettest = [...live].sort((a, b) => b.rain_today - a.rain_today).slice(0, 5).filter((r) => r.rain_today > 0);
  const d1 = fc.find((f) => f.lead_d === 1);
  const peak = hourly.reduce<(typeof hourly)[number] | null>((a, h) => (!a || h.mm > a.mm ? h : a), null);
  const todayAvg = live.length ? live.reduce((a, r) => a + r.rain_today, 0) / live.length : 0;
  const mtd = monthToDate(days);
  const yr = yearRecords(days);
  const regionText = regions.map((r) => tc(`region.${r.region}`)).join(", ");
  const monthName = (m: number) => new Intl.DateTimeFormat(locale, { month: "long", timeZone: "UTC" }).format(new Date(Date.UTC(2020, m - 1, 1)));
  const dmy = (d: string) => fmtDay(d, locale, { day: "numeric", month: "numeric", year: "numeric" });

  return (
    <div className="space-y-6">
      {/* 1. phần đầu: trạng thái hiện tại bằng biểu tượng + câu tóm tắt */}
      <section className="card overflow-hidden p-5" style={{ background: TINT[state] }}>
        <div className="flex flex-wrap items-center gap-5">
          <WeatherIcon state={state} />
          <div className="min-w-0 flex-1 space-y-1">
            <div className="text-sm text-ink-2">{t("title")}</div>
            <h1 className="text-3xl font-semibold">{t(`state.${state}`)}</h1>
            <p className="text-lg">
              {raining > 0 ? t("rainingNow", { n: raining, total: live.length }) : t("dryNow")}
              {regions.length > 0 && <> · {t("rainingIn", { regions: regionText })}</>}
            </p>
            {d1 && (
              <p className="text-ink-2">
                {t("likelyToday", {
                  p: fmtPct(d1.frac_likely_rain, locale),
                  day: fmtDay(d1.target_day_sgt, locale, { weekday: "long", day: "numeric", month: "numeric" }),
                })}
              </p>
            )}
          </div>
          <dl className="grid grid-cols-2 gap-x-6 gap-y-1 text-sm">
            <dt className="text-ink-2">{t("avgToday")}</dt><dd className="text-right font-semibold">{fmtNum(todayAvg, locale)} mm</dd>
            <dt className="text-ink-2">{t("wettestNow")}</dt>
            <dd className="text-right font-semibold">{wettest[0] ? `${fmtNum(wettest[0].rain_today, locale)} mm` : "—"}</dd>
            <dt className="text-ink-2">{t("peakHour")}</dt>
            <dd className="text-right font-semibold">{peak && peak.mm > 0 ? fmtShiftedHour(peak.h, locale) : "—"}</dd>
          </dl>
        </div>
        {active.length > 0 && (
          <ul className="mt-4 border-t border-line pt-3 text-sm">
            {active.map((a) => (
              <li key={`${a.station_id}-${a.level}-${a.episode_start}`}>
                <span style={{ color: "var(--status-critical)" }}>⚠</span> <b>{tc(a.level)}</b> ·{" "}
                <Link href={`/station/${a.station_id}`} className="hover:underline">{a.station_name}</Link>
                {" "}· {fmtNum(a.rain_mm, locale)} mm / {a.window_min}′ · {fmtTime(a.event_time, locale)}
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* mưa toàn đảo 24 giờ qua, theo giờ */}
      <section className="card p-4">
        <h2 className="font-medium">{t("last24h")}</h2>
        <p className="text-xs text-ink-2">{t("last24hNote")}</p>
        {hourly.length ? (
          <Bars x={hourly.map((h) => Math.floor(new Date(h.h).getTime() / 1000))} y={hourly.map((h) => h.mm)} shifted height={150} />
        ) : <p className="text-ink-2">{tc("noData")}</p>}
      </section>

      {/* 2. phát lại mưa 5 phút + tìm trạm, trạm mưa nhiều nhất */}
      <div className="grid gap-6 lg:grid-cols-3">
        <section className="space-y-2 lg:col-span-2">
          <div className="flex items-baseline justify-between">
            <h2 className="font-medium">{t("replay")}</h2>
            <Link href="/now" className="text-sm text-accent hover:underline">{t("openNow")}</Link>
          </div>
          <ReplayMap height={400} />
        </section>
        <section className="space-y-4">
          <StationSearch stations={st} />
          <div className="card p-4">
            <h2 className="mb-2 font-medium">{t("wettestToday")}</h2>
            {wettest.length === 0 ? <p className="text-sm text-ink-2">—</p> : (
              <table className="w-full text-sm">
                <tbody>
                  {wettest.map((r) => (
                    <tr key={r.station_id} className="border-t border-line first:border-0">
                      <td className="py-1"><Link href={`/station/${r.station_id}`} className="hover:underline">{r.station_name}</Link></td>
                      <td className="py-1 text-right">{fmtNum(r.rain_today, locale)} mm</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
          <div className="card p-4">
            <h2 className="mb-2 font-medium">{t("mapNow")}</h2>
            <LiveMap initial={rows} initialAlerts={active} height={220} fixedWin="rain_1h" />
          </div>
        </section>
      </div>

      {/* 4. kể chuyện bằng số liệu */}
      {(mtd || yr) && (
        <section className="grid gap-4 md:grid-cols-3">
          {mtd && (
            <div className="card p-4 md:col-span-2">
              <h2 className="font-medium">{ts("monthTitle", { month: monthName(mtd.month), year: mtd.year })}</h2>
              <p className="mt-1 text-3xl font-semibold">
                {fmtNum(mtd.sum, locale, 0)} mm
                <span className="ml-2 text-base font-normal text-ink-2">
                  {mtd.ratio != null && ts(mtd.ratio >= 1 ? "wetter" : "drier", { pct: fmtPct(Math.abs(mtd.ratio - 1), locale) })}
                </span>
              </p>
              {/* thanh: năm nay so với trung bình cùng kỳ (vạch đen) */}
              <div className="relative mt-3 h-4 rounded-full" style={{ background: "var(--grid)" }}
                role="img" aria-label={`${fmtNum(mtd.sum, locale, 0)} / ${fmtNum(mtd.avg, locale, 0)} mm`}>
                <div className="h-4 rounded-full" style={{ width: `${Math.min(100, (mtd.sum / Math.max(mtd.sum, mtd.avg * 1.5)) * 100)}%`, background: "var(--series-1)" }} />
                <div className="absolute top-[-4px] h-6 w-0.5" style={{ left: `${(mtd.avg / Math.max(mtd.sum, mtd.avg * 1.5)) * 100}%`, background: "var(--ink)" }} />
              </div>
              <p className="mt-2 text-sm text-ink-2">
                {ts("monthNote", { avg: fmtNum(mtd.avg, locale, 0), n: mtd.nYears, rank: mtd.rankWetter + 1, total: mtd.nYears + 1, day: dmy(mtd.lastDay) })}
              </p>
            </div>
          )}
          {yr && (
            <div className="card p-4">
              <h2 className="font-medium">{ts("yearTitle", { year: yr.year })}</h2>
              <dl className="mt-2 space-y-2 text-sm">
                <div><dt className="text-ink-2">{ts("wettestDay")}</dt><dd className="font-semibold">{dmy(yr.wettest.day)} · {fmtNum(yr.wettest.mm, locale)} mm</dd></div>
                <div><dt className="text-ink-2">{ts("wetDays")}</dt><dd className="font-semibold">{yr.wetDays} / {yr.nDays}</dd></div>
                <div><dt className="text-ink-2">{ts("longestDry")}</dt><dd className="font-semibold">{ts("days", { n: yr.longestDry })} ({ts("until", { day: dmy(yr.longestDryEnd) })})</dd></div>
                {yr.currentDry > 0 && <div><dt className="text-ink-2">{ts("currentDry")}</dt><dd className="font-semibold">{ts("days", { n: yr.currentDry })}</dd></div>}
              </dl>
              <Link href="/history" className="mt-3 inline-block text-sm text-accent hover:underline">{ts("more")}</Link>
            </div>
          )}
        </section>
      )}

      <section className="space-y-2">
        <div className="flex items-baseline justify-between">
          <h2 className="font-medium">{t("next7")}</h2>
          <Link href="/forecast" className="text-sm text-accent hover:underline">{t("openForecast")}</Link>
        </div>
        {fc.length === 0 ? <p className="text-ink-2">{tc("noData")}</p> : (
          <ForecastCards days={fc.map((f) => ({ day: f.target_day_sgt, p1: f.p_ge_1, p10: f.p_ge_10, p25: f.p_ge_25, mm: f.pred_mm, low: f.low_confidence }))} />
        )}
        {fc[0] && (
          <p className="text-xs text-muted">
            {tc("issued", { time: fmtDay(fc[0].issue_date_sgt, locale, { day: "numeric", month: "numeric", year: "numeric" }) + " 08:00" })}
          </p>
        )}
      </section>
    </div>
  );
}
