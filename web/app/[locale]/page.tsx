import { getTranslations, setRequestLocale } from "next-intl/server";
import LiveMap from "@/components/LiveMap";
import PostCard from "@/components/PostCard";
import ReplayMap from "@/components/ReplayMap";
import Skyline from "@/components/Skyline";
import MyStations from "@/components/MyStations";
import StationSearch from "@/components/StationSearch";
import WeatherIcon from "@/components/WeatherIcon";
import { Link } from "@/i18n/navigation";
import { fmtDay, fmtNum, fmtPct, fmtShiftedHour, fmtTime } from "@/lib/format";
import { listPublished } from "@/lib/blog";
import { alertsRecent, islandDays, islandForecast, islandHourly24, latest, stations } from "@/lib/queries";
import { forecastState, heroState, isNightHour, monthToDate, regionsRaining, sgtHour, yearRecords } from "@/lib/story";

export const revalidate = 60;


export default async function Home({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("home");
  const tc = await getTranslations("common");
  const ts = await getTranslations("story");
  const [rows, fc, alerts, st, hourly, days] = await Promise.all([
    latest(), islandForecast(), alertsRecent(), stations(), islandHourly24(), islandDays()]);
  const posts = await listPublished(locale, { limit: 3 }).catch(() => []);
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
  const night = isNightHour(sgtHour());
  // khối 3 giờ, đếm ngược từ giờ mới nhất; trạng thái theo tỷ lệ trạm mưa lớn nhất trong khối
  const blocks: { h: string; mm: number; state: ReturnType<typeof heroState>; night: boolean }[] = [];
  // 8 khối theo đồng hồ (giờ SGT lưu dạng UTC), khối cuối chứa giờ mới nhất; giờ thiếu số liệu bỏ qua, khối trống không vẽ
  if (hourly.length) {
    const H = 3600000, last = new Date(hourly[hourly.length - 1].h).getTime();
    for (let k = 7; k >= 0; k--) {
      const start = last - (k * 3 + 2) * H;
      const g = hourly.filter((x) => { const t0 = new Date(x.h).getTime(); return t0 >= start && t0 < start + 3 * H; });
      if (!g.length) continue;
      const h = new Date(start).toISOString();
      blocks.push({ h, mm: g.reduce((a, x) => a + x.mm, 0), state: heroState(Math.max(...g.map((x) => x.wet)), 0),
        night: isNightHour(new Date(start).getUTCHours() + 1) });
    }
  }
  const dmy = (d: string) => fmtDay(d, locale, { day: "numeric", month: "numeric", year: "numeric" });

  return (
    <div className="space-y-6">
      {/* 1. phần đầu (minh họa đường chân trời) + dự báo 7 ngày bên phải */}
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <section className="relative min-h-[280px] overflow-hidden rounded-2xl">
            <Skyline state={state} night={night} />
            <div className="hero-text relative flex min-h-[280px] flex-col justify-between gap-4 p-5 sm:p-6">
              <div className="min-w-0 space-y-1">
                <div className="text-sm opacity-90">{t("title")}</div>
                <h1 className="text-2xl font-semibold sm:text-3xl">{t(`state.${state}`)}</h1>
                <p className="max-w-xl">
                  {raining > 0 ? t("rainingNow", { n: raining, total: live.length }) : t("dryNow")}
                  {regions.length > 0 && <> · {t("rainingIn", { regions: regionText })}</>}
                </p>
              </div>
              <div className="flex flex-wrap items-end gap-x-8 gap-y-2">
                <div>
                  <div className="text-6xl font-semibold leading-none tracking-tight">{fmtNum(todayAvg, locale)}</div>
                  <div className="mt-1 text-sm opacity-90">{t("avgTodayUnit")}</div>
                </div>
                <div>
                  <div className="text-3xl font-semibold leading-none">{raining}<span className="text-lg opacity-80"> / {live.length}</span></div>
                  <div className="mt-1 text-sm opacity-90">{t("stationsWet")}</div>
                </div>
                {d1 && (
                  <p className="text-sm opacity-90 sm:ml-auto sm:max-w-56 sm:text-right">
                    {t("likelyToday", { p: fmtPct(d1.frac_likely_rain, locale),
                      day: fmtDay(d1.target_day_sgt, locale, { weekday: "long", day: "numeric", month: "numeric" }) })}
                  </p>
                )}
              </div>
            </div>
          </section>

          {/* dải 24 giờ qua, mỗi ô 3 giờ */}
          <section className="card p-4">
            <h2 className="text-xs font-medium uppercase tracking-wide text-ink-2">{t("strip")}</h2>
            {blocks.length ? (
              <ol className="mt-3 grid grid-cols-4 divide-line sm:grid-cols-8 sm:divide-x">
                {blocks.map((k) => (
                  <li key={k.h} className="flex flex-col items-center gap-1 py-1">
                    <span className="text-xs text-ink-2">{fmtShiftedHour(k.h, locale)}</span>
                    <WeatherIcon state={k.state} night={k.night} size={34} />
                    <span className="text-sm font-semibold">{fmtNum(k.mm, locale)}<span className="text-xs font-normal text-ink-2"> mm</span></span>
                  </li>
                ))}
              </ol>
            ) : <p className="text-ink-2">{tc("noData")}</p>}
            <p className="mt-2 text-xs text-muted">{t("stripNote")}</p>
          </section>

          {/* ô chỉ số */}
          <section className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {[
              { k: "avgToday", v: `${fmtNum(todayAvg, locale)} mm` },
              { k: "wettestNow", v: wettest[0] ? `${fmtNum(wettest[0].rain_today, locale)} mm` : "—", sub: wettest[0]?.station_name },
              { k: "peakHour", v: peak && peak.mm > 0 ? fmtShiftedHour(peak.h, locale) : "—", sub: peak && peak.mm > 0 ? `${fmtNum(peak.mm, locale)} mm` : undefined },
              { k: "alertsCount", v: String(active.length), warn: active.length > 0 },
            ].map((m) => (
              <div key={m.k} className="card p-3">
                <div className="text-xs text-ink-2">{t(m.k)}</div>
                <div className="mt-1 text-xl font-semibold" style={m.warn ? { color: "var(--status-critical)" } : undefined}>{m.v}</div>
                {m.sub && <div className="truncate text-xs text-muted">{m.sub}</div>}
              </div>
            ))}
          </section>

          {active.length > 0 && (
            <ul className="card space-y-1 p-4 text-sm">
              {active.map((a) => (
                <li key={`${a.station_id}-${a.level}-${a.episode_start}`}>
                  <span style={{ color: "var(--status-critical)" }}>⚠</span> <b>{tc(a.level)}</b> ·{" "}
                  <Link href={`/station/${a.station_id}`} className="hover:underline">{a.station_name}</Link>
                  {" "}· {fmtNum(a.rain_mm, locale)} mm / {a.window_min}′ · {fmtTime(a.event_time, locale)}
                </li>
              ))}
            </ul>
          )}
        </div>

        {/* dự báo 7 ngày dạng danh sách */}
        <section className="card self-start p-4">
          <h2 className="text-xs font-medium uppercase tracking-wide text-ink-2">{t("next7")}</h2>
          {fc.length === 0 ? <p className="mt-3 text-ink-2">{tc("noData")}</p> : (
            <ul className="mt-2 divide-y divide-line">
              {fc.map((f) => {
                const fs = forecastState(f.p_ge_1, f.p_ge_10, f.p_ge_25);
                return (
                  <li key={f.target_day_sgt} className={`grid grid-cols-[5rem_2.25rem_1fr_auto] items-center gap-2 py-2.5 ${f.low_confidence ? "opacity-70" : ""}`}>
                    <span className="text-sm text-ink-2">{fmtDay(f.target_day_sgt, locale, { weekday: "short", day: "numeric", month: "numeric" })}</span>
                    <WeatherIcon state={fs} size={30} />
                    <span className="text-sm font-medium">{t(`fc.${fs}`)}</span>
                    <span className="text-right text-sm">
                      <b>{fmtPct(f.p_ge_1, locale)}</b>
                      <span className="block text-xs text-muted">~{fmtNum(f.pred_mm, locale)} mm</span>
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
          <p className="mt-2 text-xs text-muted">
            % = {t("fc.chance")} ≥ 1 mm{fc[0] && <> · {tc("issued", { time: fmtDay(fc[0].issue_date_sgt, locale, { day: "numeric", month: "numeric", year: "numeric" }) + " 08:00" })}</>}
            {fc.some((f) => f.low_confidence) && <> · {tc("lowConfidence")}</>}
          </p>
          <Link href="/forecast" className="mt-2 inline-block text-sm text-accent hover:underline">{t("openForecast")}</Link>
        </section>
      </div>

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
          <MyStations />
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

      {posts.length > 0 && (
        <section className="space-y-3">
          <div className="flex items-baseline justify-between">
            <h2 className="text-lg font-semibold">{t("latestPosts")}</h2>
            <Link href="/blog" className="text-sm text-accent hover:underline">{t("allPosts")}</Link>
          </div>
          <div className="grid gap-4 md:grid-cols-3">
            {posts.map((p) => <PostCard key={p.id} post={p} locale={locale} />)}
          </div>
        </section>
      )}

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

    </div>
  );
}
