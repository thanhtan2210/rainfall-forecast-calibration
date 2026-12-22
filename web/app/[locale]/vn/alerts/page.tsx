import { getTranslations, setRequestLocale } from "next-intl/server";
import RainMap, { VN_VIEW } from "@/components/RainMap";
import { Link } from "@/i18n/navigation";
import { fmtDay, fmtNum, fmtPct } from "@/lib/format";
import { vnAlertHistory, vnLatest, vnObservedHeavy } from "@/lib/queries_vn";

export const revalidate = 900;

export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  return { title: (await getTranslations({ locale, namespace: "vn.al" }))("title") };
}

const HEAVY = 50;       // mưa to: ≥ 50 mm/24 giờ (quy ước KTTV)
const VERY_HEAVY = 100; // mưa rất to: ≥ 100 mm/24 giờ

/** Cảnh báo mưa lớn Việt Nam: (1) dự báo ≥ 10 mm có kết luận "mưa" của bản tin mới nhất, (2) các cảnh báo đã phát
 *  30 ngày qua so với số đo, (3) mưa to đo được ở trạm 30 ngày qua. */
export default async function VnAlerts({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("vn");
  const ta = await getTranslations("vn.al");
  const [latest, hist, heavy] = await Promise.all([
    vnLatest().catch(() => null), vnAlertHistory(30).catch(() => []), vnObservedHeavy(HEAVY, 30).catch(() => []),
  ]);
  const dmy = (d: string) => fmtDay(d, locale, { weekday: "short", day: "numeric", month: "numeric" });
  const active = latest ? hist.filter((r) => r.issue_date === latest.issue_date) : [];
  const done = hist.filter((r) => r.rain_mm != null);
  const hits = done.filter((r) => (r.rain_mm ?? 0) >= 10).length;
  const level = (mm: number) => (mm >= VERY_HEAVY ? "veryHeavy" : "heavy");

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-semibold">{ta("title")}</h1>
        <p className="text-ink-2">{ta("subtitle")}</p>
      </div>

      <section className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-2 lg:col-span-2">
          <h2 className="font-medium">{ta("activeTitle")}</h2>
          <RainMap view={VN_VIEW} height={440} stationPath="/vn/station/" breaks={[0.6, 0.7, 0.8, 0.9, 0.95, 0.99]}
            points={active.map((r) => ({
              id: r.wmo, name: r.name, lat: r.lat, lon: r.lon, v: r.p,
              label: `${dmy(r.target_day)} · ${t("leadN", { n: r.lead_d })} · ${t("prob", { p: fmtPct(r.p, locale) })}`,
            }))} />
        </div>
        <div className="card space-y-2 p-4 text-sm">
          {!latest ? <p>{ta("none")}</p> : active.length === 0
            ? <p>{ta("noneActive", { day: dmy(latest.issue_date) })}</p>
            : (
              <ul className="space-y-1">
                {active.map((r) => (
                  <li key={`${r.wmo}-${r.lead_d}`}>
                    <Link href={`/vn/station/${r.wmo}`} className="font-medium underline">{r.name}</Link>{" "}
                    <span className="text-ink-2">{dmy(r.target_day)} · {fmtPct(r.p, locale)}</span>
                  </li>
                ))}
              </ul>
            )}
          <p className="text-xs text-muted">{ta("rule")}</p>
        </div>
      </section>

      <section className="card overflow-x-auto p-4">
        <h2 className="font-medium">{ta("histTitle")}</h2>
        <p className="text-sm text-ink-2">
          {done.length ? ta("histSummary", { n: done.length, hits, pct: fmtPct(hits / done.length, locale) }) : ta("histEmpty")}
        </p>
        {hist.length > 0 && (
          <table className="mt-2 w-full text-sm">
            <thead className="text-left text-muted">
              <tr><th className="font-normal">{t("station")}</th><th className="font-normal">{ta("day")}</th>
                <th className="font-normal">{t("lead")}</th><th className="font-normal">{t("probCol")}</th>
                <th className="font-normal">{ta("measured")}</th></tr>
            </thead>
            <tbody>
              {hist.map((r) => (
                <tr key={`${r.wmo}-${r.issue_date}-${r.lead_d}`} className="border-t border-line">
                  <td className="py-1"><Link href={`/vn/station/${r.wmo}`} className="underline">{r.name}</Link></td>
                  <td>{dmy(r.target_day)}</td><td>{t("leadN", { n: r.lead_d })}</td><td>{fmtPct(r.p, locale)}</td>
                  <td>{r.rain_mm == null ? <span className="text-muted">{ta("pending")}</span>
                    : <>{fmtNum(r.rain_mm, locale)} mm {r.rain_mm >= 10 ? "✓" : "✗"}</>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="card overflow-x-auto p-4">
        <h2 className="font-medium">{ta("obsTitle")}</h2>
        <p className="text-sm text-ink-2">{ta("obsNote")}</p>
        {!heavy.length ? <p className="mt-2 text-sm">{ta("obsEmpty")}</p> : (
          <table className="mt-2 w-full text-sm">
            <thead className="text-left text-muted">
              <tr><th className="font-normal">{ta("day")}</th><th className="font-normal">{t("station")}</th>
                <th className="font-normal">{t("regionCol")}</th><th className="font-normal">{ta("measured")}</th>
                <th className="font-normal">{ta("level")}</th></tr>
            </thead>
            <tbody>
              {heavy.map((r) => (
                <tr key={`${r.wmo}-${r.day}`} className="border-t border-line">
                  <td className="py-1">{dmy(r.day)}</td>
                  <td><Link href={`/vn/station/${r.wmo}`} className="underline">{r.name}</Link></td>
                  <td>{t(`region.${r.region}`)}</td><td className="font-medium">{fmtNum(r.rain_mm, locale)} mm</td>
                  <td>{ta(level(r.rain_mm))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
