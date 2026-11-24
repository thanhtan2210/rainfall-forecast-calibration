import { getTranslations, setRequestLocale } from "next-intl/server";
import ForecastCards from "@/components/ForecastCards";
import LiveMap from "@/components/LiveMap";
import StationSearch from "@/components/StationSearch";
import { Link } from "@/i18n/navigation";
import { fmtDay, fmtNum, fmtPct, fmtTime } from "@/lib/format";
import { alertsRecent, islandForecast, latest, stations } from "@/lib/queries";

export const revalidate = 60;

export default async function Home({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("home");
  const tc = await getTranslations("common");
  const [rows, fc, alerts, st] = await Promise.all([latest(), islandForecast(), alertsRecent(), stations()]);
  const live = rows.filter((r) => !r.stale);
  const raining = live.filter((r) => r.rain_1h > 0).length;
  const active = alerts.filter((a) => a.active);
  const wettest = [...live].sort((a, b) => b.rain_today - a.rain_today).slice(0, 5).filter((r) => r.rain_today > 0);
  const d1 = fc.find((f) => f.lead_d === 1);
  return (
    <div className="space-y-6">
      <section className="space-y-1">
        <h1 className="text-2xl font-semibold">{t("title")}</h1>
        <p className="text-lg">{raining > 0 ? t("rainingNow", { n: raining, total: live.length }) : t("dryNow")}</p>
        {d1 && (
          <p className="text-ink-2">
            {t("likelyToday", {
              p: fmtPct(d1.frac_likely_rain, locale),
              day: fmtDay(d1.target_day_sgt, locale, { weekday: "long", day: "numeric", month: "numeric" }),
            })}
          </p>
        )}
      </section>

      <section className={`card p-4 ${active.length ? "border-l-4" : ""}`}
        style={active.length ? { borderLeftColor: "var(--status-critical)" } : undefined}>
        <div className="font-medium">{active.length ? `⚠ ${t("alertsNow")}` : t("noAlerts")}</div>
        {active.length > 0 && (
          <ul className="mt-1 text-sm">
            {active.map((a) => (
              <li key={`${a.station_id}-${a.level}-${a.episode_start}`}>
                <b>{tc(a.level)}</b> · <Link href={`/station/${a.station_id}`} className="hover:underline">{a.station_name}</Link>
                {" "}· {fmtNum(a.rain_mm, locale)} mm / {a.window_min}′ · {fmtTime(a.event_time, locale)}
              </li>
            ))}
          </ul>
        )}
      </section>

      <div className="grid gap-6 lg:grid-cols-3">
        <section className="space-y-2 lg:col-span-2">
          <div className="flex items-baseline justify-between">
            <h2 className="font-medium">{t("mapNow")}</h2>
            <Link href="/now" className="text-sm text-accent hover:underline">{t("openNow")}</Link>
          </div>
          <LiveMap initial={rows} initialAlerts={active} height={380} fixedWin="rain_1h" />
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
        </section>
      </div>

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
