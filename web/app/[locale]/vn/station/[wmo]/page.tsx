import { getTranslations, setRequestLocale } from "next-intl/server";
import { notFound } from "next/navigation";
import Bars from "@/components/Bars";
import ClimateTable from "@/components/ClimateTable";
import { Link } from "@/i18n/navigation";
import { fmtDay, fmtNum, fmtPct } from "@/lib/format";
import { vnStation, vnStationClimate, vnStationForecasts, vnStationMonthToDate, vnStationObs, vnStationSkill } from "@/lib/queries_vn";

export const revalidate = 900;

export async function generateMetadata({ params }: { params: Promise<{ locale: string; wmo: string }> }) {
  const { locale, wmo } = await params;
  const s = /^\d{5}$/.test(wmo) ? await vnStation(wmo).catch(() => null) : null;
  return { title: s ? (await getTranslations({ locale, namespace: "vn.st" }))("title", { name: s.name }) : wmo };
}

/** Trang trạm Việt Nam: dự báo bản tin mới nhất, mưa đo 90 ngày, dự báo cũ so với số đo, độ chính xác riêng của trạm. */
export default async function VnStationPage({ params, searchParams }:
  { params: Promise<{ locale: string; wmo: string }>; searchParams: Promise<{ tab?: string }> }) {
  const { locale, wmo } = await params;
  const tab = (await searchParams).tab === "climate" ? "climate" : "forecast";
  setRequestLocale(locale);
  if (!/^\d{5}$/.test(wmo)) notFound();
  const s = await vnStation(wmo);
  if (!s) notFound();
  const t = await getTranslations("vn");
  const ts = await getTranslations("vn.st");
  const tc = await getTranslations("common");
  const tcl = await getTranslations("climate");
  const tcsv = await getTranslations("csv");
  const pill = (on: boolean) => `rounded-md px-3 py-1 ${on ? "bg-page font-medium text-ink" : "text-ink-2 hover:bg-page"}`;
  const header = (
    <div className="space-y-2">
      <p className="text-sm"><Link href="/vn/forecast" className="text-accent hover:underline">{ts("back")}</Link></p>
      <h1 className="text-2xl font-semibold">{s.name}</h1>
      <p className="text-sm text-ink-2">
        {t(`region.${s.region}`)} · WMO {s.wmo} · {fmtNum(s.lat, locale, 2)}°N {fmtNum(s.lon, locale, 2)}°E
        {s.elev_m != null && ` · ${ts("elev", { m: Math.round(s.elev_m) })}`}
      </p>
      <div className="flex gap-1 text-sm">
        <Link href={`/vn/station/${wmo}`} className={pill(tab === "forecast")}>{ts("tabForecast")}</Link>
        <Link href={{ pathname: `/vn/station/${wmo}`, query: { tab: "climate" } }} className={pill(tab === "climate")}>{tcl("title")}</Link>
      </div>
    </div>
  );
  if (tab === "climate") {
    const [clim, mtd] = await Promise.all([vnStationClimate(wmo), vnStationMonthToDate(wmo)]);
    return (
      <div className="space-y-4">
        {header}
        <section className="card p-4">
          <h2 className="mb-2 font-medium">{tcl("title")}</h2>
          {clim.length ? <ClimateTable rows={clim} mtd={mtd} /> : <p className="text-ink-2">{tc("noData")}</p>}
          <p className="mt-2 text-xs text-ink-2">{ts("climNote")}</p>
        </section>
        <a download href={`/api/csv/vn?type=daily&station=${wmo}`} className="text-sm text-accent hover:underline">{tcsv("daily")} (CSV)</a>
      </div>
    );
  }
  const [obs, fc, skill] = await Promise.all([vnStationObs(wmo, 90), vnStationForecasts(wmo, 30), vnStationSkill(wmo)]);
  const dmy = (d: string) => fmtDay(d, locale, { weekday: "short", day: "numeric", month: "numeric" });
  const lastIssue = fc.reduce((m, r) => (r.issue_date > m ? r.issue_date : m), "");
  const next = fc.filter((r) => r.issue_date === lastIssue).sort((a, b) => a.lead_d - b.lead_d || a.threshold_mm - b.threshold_mm);
  const past = fc.filter((r) => r.rain_mm != null && r.threshold_mm === 1);
  const total = obs.reduce((a, r) => a + r.rain_mm, 0);
  const wet = obs.filter((r) => r.rain_mm >= 1).length;
  const maxDay = obs.reduce<(typeof obs)[number] | null>((m, r) => (!m || r.rain_mm > m.rain_mm ? r : m), null);
  const secs = (d: string) => Date.parse(`${d}T00:00:00Z`) / 1000;

  return (
    <div className="space-y-4">
      {header}

      <section className="card overflow-x-auto p-4">
        <h2 className="font-medium">{ts("next")}</h2>
        {!next.length ? <p className="mt-2 text-sm">{tc("noData")}</p> : (
          <>
            <p className="text-xs text-muted">{t("issued", { day: dmy(lastIssue) })}</p>
            <table className="mt-2 w-full text-sm [&_td]:pr-3 [&_th]:pr-3">
              <thead className="text-left text-muted">
                <tr><th className="font-normal">{ts("rainDay")}</th><th className="font-normal">{t("threshold")}</th>
                  <th className="font-normal">{t("probCol")}</th><th className="font-normal">{t("decisionCol")}</th>
                  <th className="font-normal">{t("rawCol")}</th></tr>
              </thead>
              <tbody>
                {next.map((r) => (
                  <tr key={`${r.lead_d}-${r.threshold_mm}`} className={`border-t border-line ${r.threshold_mm === 1 ? "" : "text-ink-2"}`}>
                    <td className="py-1">{r.threshold_mm === 1 ? `${dmy(r.target_day)} (${t("leadN", { n: r.lead_d })})` : ""}</td>
                    <td>≥ {r.threshold_mm} mm</td><td>{fmtPct(r.p, locale)}</td>
                    <td className={r.decision === "uncertain" ? "text-muted" : r.decision === "rain" ? "font-medium" : ""}>
                      {t(`decision.${r.decision}`)}</td>
                    <td>{r.threshold_mm === 1 && r.fcst_mean_mm != null ? `${fmtNum(r.fcst_mean_mm, locale)} mm` : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </section>

      <section className="card p-4">
        <h2 className="font-medium">{ts("obsTitle")}</h2>
        <p className="text-sm text-ink-2">
          {obs.length
            ? ts("obsSummary", { total: fmtNum(total, locale), wet, n: obs.length,
                max: maxDay ? fmtNum(maxDay.rain_mm, locale) : "—", day: maxDay ? dmy(maxDay.day) : "—" })
            : ts("noObs")}
        </p>
        {obs.length > 0 && <div className="mt-2"><Bars x={obs.map((r) => secs(r.day))} y={obs.map((r) => r.rain_mm)} shifted daily /></div>}
        <p className="mt-1 text-xs text-muted">{ts("obsNote")}</p>
      </section>

      <section className="card overflow-x-auto p-4">
        <h2 className="font-medium">{ts("pastTitle")}</h2>
        {!past.length ? <p className="mt-2 text-sm">{t("noScore")}</p> : (
          <table className="mt-2 w-full text-sm [&_td]:pr-3 [&_th]:pr-3">
            <thead className="text-left text-muted">
              <tr><th className="font-normal">{ts("rainDay")}</th><th className="font-normal">{t("lead")}</th>
                <th className="font-normal">{t("probCol")}</th><th className="font-normal">{t("decisionCol")}</th>
                <th className="font-normal">{ts("measured")}</th><th className="font-normal">{ts("result")}</th></tr>
            </thead>
            <tbody>
              {past.map((r) => (
                <tr key={`${r.target_day}-${r.lead_d}`} className="border-t border-line">
                  <td className="py-1">{dmy(r.target_day)}</td><td>{t("leadN", { n: r.lead_d })}</td>
                  <td>{fmtPct(r.p, locale)}</td><td className={r.decision === "uncertain" ? "text-muted" : ""}>{t(`decision.${r.decision}`)}</td>
                  <td>{fmtNum(r.rain_mm, locale)} mm</td>
                  <td>{r.correct ? "✓" : "✗"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="card overflow-x-auto p-4">
        <h2 className="font-medium">{ts("skillTitle")}</h2>
        {!skill.length ? <p className="mt-2 text-sm">{t("noScore")}</p> : (
          <table className="mt-2 w-full text-sm [&_td]:pr-3 [&_th]:pr-3">
            <thead className="text-left text-muted">
              <tr><th className="font-normal">{t("threshold")}</th><th className="font-normal">{t("lead")}</th>
                <th className="font-normal">{t("nCol")}</th><th className="font-normal">{t("accAll")}</th>
                <th className="font-normal">{t("accDecided")}</th><th className="font-normal">{t("coverage")}</th>
                <th className="font-normal">{t("accBase")}</th></tr>
            </thead>
            <tbody>
              {skill.map((k) => (
                <tr key={`${k.threshold_mm}-${k.lead_d}`} className="border-t border-line">
                  <td className="py-1">≥ {k.threshold_mm} mm</td><td>{t("leadN", { n: k.lead_d })}</td><td>{k.n}</td>
                  <td className="font-medium">{fmtPct(k.acc, locale)}</td><td>{fmtPct(k.decided_acc, locale)}</td>
                  <td>{fmtPct(k.coverage, locale)}</td><td>{fmtPct(k.base, locale)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="mt-1 text-xs text-muted">{ts("skillNote")}</p>
      </section>
      <a download href={`/api/csv/vn?type=daily&station=${wmo}`} className="text-sm text-accent hover:underline">{tcsv("daily")} (CSV)</a>
    </div>
  );
}
