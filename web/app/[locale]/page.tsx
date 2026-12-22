import { getTranslations, setRequestLocale } from "next-intl/server";
import Bars from "@/components/Bars";
import Legend from "@/components/Legend";
import RainMap, { VN_VIEW } from "@/components/RainMap";
import { Link } from "@/i18n/navigation";
import { fmtDay, fmtNum, fmtPct } from "@/lib/format";
import { vnDayObs, vnForecast, vnLatest, vnModel, vnObservedHeavy, vnRecentDays, vnSkill, vnWeekTotals } from "@/lib/queries_vn";

export const revalidate = 900;

export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  return { title: (await getTranslations({ locale, namespace: "vn.ov" }))("title") };
}

const REGIONS = ["bac", "trung", "nam"] as const;
const DAY_BREAKS = [1, 5, 10, 25, 50, 100];   // mm/24 giờ

/** Tổng quan Việt Nam: mưa đo được ngày gần nhất, dự báo ngày mai theo miền, cảnh báo, trạm mưa nhiều nhất 7 ngày,
 *  độ chính xác của model. Mỗi khối dẫn tới trang chi tiết. */
export default async function VnOverview({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("vn");
  const to = await getTranslations("vn.ov");
  const [days, latest, week, heavy, model, skill] = await Promise.all([
    vnRecentDays(30).catch(() => []), vnLatest().catch(() => null), vnWeekTotals(7).catch(() => []),
    vnObservedHeavy(50, 30).catch(() => []), vnModel().catch(() => null), vnSkill(90).catch(() => []),
  ]);
  const lastDay = days.find((d) => d.n >= 10) ?? days[0];
  const [obs, fc] = await Promise.all([
    lastDay ? vnDayObs(lastDay.day) : Promise.resolve([]),
    latest ? vnForecast(latest.issue_date, latest.model_version) : Promise.resolve([]),
  ]);
  const tomorrow = fc.filter((r) => r.lead_d === 1 && r.threshold_mm === 1);
  const heavyNext = fc.filter((r) => r.threshold_mm === 10 && r.decision === "rain");
  const dmy = (d: string) => fmtDay(d, locale, { weekday: "long", day: "numeric", month: "numeric" });
  const dm = (d: string) => fmtDay(d, locale, { day: "numeric", month: "numeric" });
  const wettest = obs[0];
  const strip = [...days].reverse().slice(-14);
  const h = model?.holdout?.results["1mm_lead1"];
  const live = skill.find((s) => s.threshold_mm === 1 && s.lead_d === 1);
  const secs = (d: string) => Date.parse(`${d}T00:00:00Z`) / 1000;
  const tile = "card p-4";

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-semibold">{to("title")}</h1>
        <p className="text-ink-2">{to("subtitle")}</p>
      </div>

      <section className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className={tile}>
          <p className="text-sm text-ink-2">{lastDay ? to("kpiDay", { day: dm(lastDay.day) }) : to("kpiDayNone")}</p>
          <p className="text-2xl font-semibold">{lastDay ? `${lastDay.wet}/${lastDay.n}` : "—"}</p>
          <p className="text-xs text-ink-2">{to("kpiDaySub")}</p>
        </div>
        <div className={tile}>
          <p className="text-sm text-ink-2">{to("kpiMax")}</p>
          <p className="text-2xl font-semibold">{wettest ? `${fmtNum(wettest.rain_mm, locale)} mm` : "—"}</p>
          <p className="text-xs text-ink-2">{wettest ? `${wettest.name} · ${t(`region.${wettest.region}`)}` : ""}</p>
        </div>
        <div className={tile}>
          <p className="text-sm text-ink-2">{to("kpiTomorrow")}</p>
          <p className="text-2xl font-semibold">
            {tomorrow.length ? `${tomorrow.filter((r) => r.decision === "rain").length} / ${tomorrow.length}` : "—"}
          </p>
          <p className="text-xs text-ink-2">
            {tomorrow.length ? to("kpiTomorrowSub", { u: tomorrow.filter((r) => r.decision === "uncertain").length }) : ""}
          </p>
        </div>
        <div className={tile}>
          <p className="text-sm text-ink-2">{to("kpiAcc")}</p>
          <p className="text-2xl font-semibold">{fmtPct(live?.decided_acc ?? h?.blend.concl_acc, locale)}</p>
          <p className="text-xs text-ink-2">
            {live ? to("kpiAccLive", { cov: fmtPct(live.coverage, locale), n: live.n })
              : h ? to("kpiAccHoldout", { cov: fmtPct(h.blend.coverage, locale) }) : ""}
          </p>
        </div>
      </section>

      <section className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-2 lg:col-span-2">
          <h2 className="font-medium">{lastDay ? to("mapTitle", { day: dmy(lastDay.day) }) : to("kpiDayNone")}</h2>
          <RainMap view={VN_VIEW} height={480} stationPath="/vn/station/" breaks={DAY_BREAKS}
            points={obs.map((r) => ({ id: r.wmo, name: r.name, lat: r.lat, lon: r.lon, v: r.rain_mm,
              label: `${fmtNum(r.rain_mm, locale)} mm` }))} />
          <Legend breaks={DAY_BREAKS} fmt={(x) => `${fmtNum(x, locale, 0)} mm`} title={to("mapLegend")} />
          <Link href="/vn/now" className="text-sm text-accent hover:underline">{to("toNow")}</Link>
        </div>
        <div className="space-y-3">
          <div className="card p-4">
            <h2 className="font-medium">{to("tomorrowTitle")}</h2>
            {!tomorrow.length ? <p className="mt-1 text-sm">{t("noScore")}</p> : (
              <>
                <p className="text-xs text-ink-2">{t("rainDay", { day: dm(tomorrow[0].target_day), mm: 1 })}</p>
                <ul className="mt-2 space-y-2 text-sm">
                  {REGIONS.map((g) => {
                    const rs = tomorrow.filter((r) => r.region === g);
                    const p = rs.length ? rs.reduce((a, r) => a + r.p, 0) / rs.length : null;
                    return (
                      <li key={g}>
                        <div className="flex justify-between"><span>{t(`region.${g}`)}</span><b>{fmtPct(p, locale)}</b></div>
                        <div className="mt-1 h-1.5 overflow-hidden rounded bg-page">
                          <div className="h-full bg-accent" style={{ width: `${Math.round((p ?? 0) * 100)}%` }} />
                        </div>
                        <p className="text-xs text-ink-2">
                          {t("decision.rain")} {rs.filter((r) => r.decision === "rain").length} · {t("decision.dry")}{" "}
                          {rs.filter((r) => r.decision === "dry").length} · {t("decision.uncertain")}{" "}
                          {rs.filter((r) => r.decision === "uncertain").length}
                        </p>
                      </li>
                    );
                  })}
                </ul>
                <p className="mt-2 text-xs text-ink-2">{to("regionMean")}</p>
              </>
            )}
            <Link href="/vn/forecast" className="mt-2 inline-block text-sm text-accent hover:underline">{to("toForecast")}</Link>
          </div>
          <div className="card p-4 text-sm">
            <h2 className="font-medium">{to("alertTitle")}</h2>
            <p className="mt-1">
              {heavyNext.length ? to("alertNext", { n: new Set(heavyNext.map((r) => r.wmo)).size }) : to("alertNone")}
            </p>
            <p className="text-ink-2">{to("alertObs", { n: heavy.length })}</p>
            <Link href="/vn/alerts" className="mt-2 inline-block text-accent hover:underline">{to("toAlerts")}</Link>
          </div>
        </div>
      </section>

      <section className="grid gap-4 lg:grid-cols-2">
        <div className="card p-4">
          <h2 className="font-medium">{to("stripTitle")}</h2>
          <p className="text-xs text-ink-2">{to("stripNote")}</p>
          {strip.length > 0 && <div className="mt-2"><Bars x={strip.map((d) => secs(d.day))} y={strip.map((d) => d.mean_mm)} shifted daily height={160} /></div>}
        </div>
        <div className="card overflow-x-auto p-4">
          <h2 className="font-medium">{to("weekTitle")}</h2>
          <table className="mt-2 w-full text-sm [&_td]:pr-3">
            <tbody>
              {week.slice(0, 8).map((r) => (
                <tr key={r.wmo} className="border-t border-line">
                  <td className="py-1"><Link href={`/vn/station/${r.wmo}`} className="text-accent hover:underline">{r.name}</Link></td>
                  <td className="text-ink-2">{t(`region.${r.region}`)}</td>
                  <td className="text-right font-medium">{fmtNum(r.total_mm, locale)} mm</td>
                </tr>
              ))}
            </tbody>
          </table>
          <Link href="/vn/history" className="mt-2 inline-block text-sm text-accent hover:underline">{to("toHistory")}</Link>
        </div>
      </section>

      {h && (
        <section className="card p-4 text-sm">
          <h2 className="font-medium">{to("modelTitle")}</h2>
          <p className="mt-1 text-ink-2">
            {to("modelText", { all: fmtPct(h.blend.acc, locale), concl: fmtPct(h.blend.concl_acc, locale),
              cov: fmtPct(h.blend.coverage, locale), base: fmtPct(h.base, locale), raw: fmtPct(h.raw, locale) })}
          </p>
          <Link href="/vn/accuracy" className="mt-2 inline-block text-accent hover:underline">{to("toAccuracy")}</Link>
        </section>
      )}

      <p className="text-xs text-muted">
        {t("sources")} <Link href="/singapore" className="text-accent hover:underline">{t("toSingapore")}</Link>
      </p>
    </div>
  );
}
