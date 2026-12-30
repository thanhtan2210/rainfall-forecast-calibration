import { getTranslations, setRequestLocale } from "next-intl/server";
import Legend from "@/components/Legend";
import RainMap, { VN_VIEW } from "@/components/RainMap";
import { Link } from "@/i18n/navigation";
import { fmtDay, fmtNum, fmtPct, PROB_BREAKS } from "@/lib/format";
import { vnForecast, vnLatest, vnSkill, type VnFc } from "@/lib/queries_vn";

export const revalidate = 900;

const LEADS = [1, 2, 3] as const;
const MMS = [1, 5, 10] as const;
const REGIONS = ["bac", "trung", "nam"] as const;

export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  return { title: (await getTranslations({ locale, namespace: "vn" }))("fcTitle") };
}

function pick<T extends number>(v: string | string[] | undefined, allowed: readonly T[], dflt: T): T {
  const n = Number(Array.isArray(v) ? v[0] : v);
  return (allowed as readonly number[]).includes(n) ? (n as T) : dflt;
}

export default async function VnForecast({ params, searchParams }:
  { params: Promise<{ locale: string }>; searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const { locale } = await params;
  const sp = await searchParams;
  setRequestLocale(locale);
  const t = await getTranslations("vn");
  const tc = await getTranslations("common");
  const lead = pick(sp.lead, LEADS, 1);
  const mm = pick(sp.mm, MMS, 1);
  const latest = await vnLatest().catch(() => null);
  const [rows, skill] = latest
    ? await Promise.all([vnForecast(latest.issue_date, latest.model_version), vnSkill(90)])
    : [[] as VnFc[], await vnSkill(90).catch(() => [])];
  const sel = rows.filter((r) => r.lead_d === lead && r.threshold_mm === mm);
  const day = sel[0]?.target_day;
  const dmy = (d: string) => fmtDay(d, locale, { weekday: "short", day: "numeric", month: "numeric", year: "numeric" });
  const count = (g: VnFc[], d: VnFc["decision"]) => g.filter((r) => r.decision === d).length;
  const href = (l: number, m: number) => ({ pathname: "/vn/forecast", query: { lead: l, mm: m } });

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-semibold">{t("fcTitle")}</h1>
        <p className="text-ink-2">{t("subtitle")}</p>
        {latest && (
          <p className="text-sm text-ink-2">{t("issued", { day: dmy(latest.issue_date) })}</p>
        )}
      </div>

      {!latest ? <p>{tc("noData")}</p> : (
        <>
          <div className="flex flex-wrap gap-4 text-sm">
            <div className="flex items-center gap-1">
              <span className="text-ink-2">{t("lead")}</span>
              {LEADS.map((l) => (
                <Link key={l} href={href(l, mm)} aria-current={l === lead ? "true" : undefined}
                  className={`rounded-md px-2 py-1 ${l === lead ? "bg-page font-medium text-ink" : "text-ink-2 hover:bg-page"}`}>
                  {t("leadN", { n: l })}
                </Link>
              ))}
            </div>
            <div className="flex items-center gap-1">
              <span className="text-ink-2">{t("threshold")}</span>
              {MMS.map((m) => (
                <Link key={m} href={href(lead, m)} aria-current={m === mm ? "true" : undefined}
                  className={`rounded-md px-2 py-1 ${m === mm ? "bg-page font-medium text-ink" : "text-ink-2 hover:bg-page"}`}>
                  ≥ {m} mm
                </Link>
              ))}
            </div>
          </div>

          <section className="grid gap-4 lg:grid-cols-3">
            <div className="space-y-2 lg:col-span-2">
              {day && <h2 className="font-medium">{t("rainDay", { day: dmy(day), mm })}</h2>}
              <RainMap view={VN_VIEW} height={520} stationPath="/vn/station/" breaks={PROB_BREAKS}
                points={sel.map((r) => ({
                  id: r.wmo, name: r.name, lat: r.lat, lon: r.lon, v: r.p, muted: r.decision === "uncertain",
                  label: `${t("prob", { p: fmtPct(r.p, locale) })} · ${t(`decision.${r.decision}`)}`
                    + (r.fcst_mean_mm != null ? ` · ${t("raw", { mm: fmtNum(r.fcst_mean_mm, locale) })}` : ""),
                }))} />
              <Legend breaks={PROB_BREAKS} fmt={(x) => fmtPct(x, locale)} title={t("legend", { mm })} />
              <p className="text-xs text-muted">{t("mutedNote")}</p>
            </div>
            <div className="space-y-3">
              <div className="card p-4">
                <h2 className="font-medium">{t("byRegion")}</h2>
                <table className="mt-2 w-full text-sm [&_td]:pr-3 [&_th]:pr-3">
                  <thead className="text-left text-muted">
                    <tr><th className="font-normal" /><th className="font-normal">{t("decision.rain")}</th>
                      <th className="font-normal">{t("decision.dry")}</th><th className="font-normal">{t("decision.uncertain")}</th></tr>
                  </thead>
                  <tbody>
                    {REGIONS.map((g) => {
                      const rs = sel.filter((r) => r.region === g);
                      return (
                        <tr key={g} className="border-t border-line">
                          <td className="py-1">{t(`region.${g}`)}</td>
                          <td>{count(rs, "rain")}</td><td>{count(rs, "dry")}</td><td>{count(rs, "uncertain")}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <div className="card p-4 text-sm text-ink-2">
                <h2 className="font-medium text-ink">{t("howTitle")}</h2>
                <p className="mt-1">{t("how")}</p>
              </div>
            </div>
          </section>

          <section className="card overflow-x-auto p-4">
            <h2 className="font-medium">{t("stations")}</h2>
            <table className="mt-2 w-full text-sm [&_td]:pr-3 [&_th]:pr-3">
              <thead className="text-left text-muted">
                <tr><th className="font-normal">{t("station")}</th><th className="hidden font-normal sm:table-cell">{t("regionCol")}</th>
                  <th className="font-normal">{t("probCol")}</th><th className="font-normal">{t("decisionCol")}</th>
                  <th className="font-normal">{t("rawCol")}</th></tr>
              </thead>
              <tbody>
                {sel.map((r) => (
                  <tr key={r.wmo} className="border-t border-line">
                    <td className="py-1"><Link href={`/vn/station/${r.wmo}`} className="text-accent hover:underline">{r.name}</Link></td><td className="hidden sm:table-cell">{t(`region.${r.region}`)}</td><td>{fmtPct(r.p, locale)}</td>
                    <td className={`whitespace-nowrap ${r.decision === "uncertain" ? "text-ink-2" : ""}`}>{t(`decision.${r.decision}`)}</td>
                    <td className="whitespace-nowrap">{r.fcst_mean_mm != null ? `${fmtNum(r.fcst_mean_mm, locale)} mm` : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </>
      )}

      <section className="card overflow-x-auto p-4">
        <h2 className="font-medium">{t("skillTitle")}</h2>
        <p className="text-sm text-ink-2">{t("skillNote")}</p>
        {skill.length === 0 ? <p className="mt-2 text-sm">{t("noScore")}</p> : (
          <table className="mt-2 w-full text-sm [&_td]:pr-3 [&_th]:pr-3">
            <thead className="text-left text-muted">
              <tr><th className="font-normal">{t("threshold")}</th><th className="font-normal">{t("lead")}</th>
                <th className="font-normal">{t("nCol")}</th><th className="font-normal">{t("accAll")}</th>
                <th className="font-normal">{t("accDecided")}</th><th className="font-normal">{t("coverage")}</th>
                <th className="font-normal">{t("accRaw")}</th><th className="font-normal">{t("accBase")}</th></tr>
            </thead>
            <tbody>
              {skill.map((s) => (
                <tr key={`${s.threshold_mm}-${s.lead_d}`} className="border-t border-line">
                  <td className="py-1">≥ {s.threshold_mm} mm</td><td>{t("leadN", { n: s.lead_d })}</td><td>{s.n}</td>
                  <td className="font-medium">{fmtPct(s.acc, locale)}</td><td>{fmtPct(s.decided_acc, locale)}</td>
                  <td>{fmtPct(s.coverage, locale)}</td><td>{fmtPct(s.raw_acc, locale)}</td><td>{fmtPct(s.base, locale)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <p className="text-xs text-muted">
        {t("sources")} <a download href="/api/csv/vn?type=forecast" className="text-accent hover:underline">{t("csv")}</a>
      </p>
    </div>
  );
}
