import { getTranslations, setRequestLocale } from "next-intl/server";
import Bars from "@/components/Bars";
import Legend from "@/components/Legend";
import RainMap, { VN_VIEW } from "@/components/RainMap";
import { Link } from "@/i18n/navigation";
import { fmtDay, fmtNum } from "@/lib/format";
import { vnDayObs, vnRecentDays, vnWeekTotals } from "@/lib/queries_vn";

export const revalidate = 900;

export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  return { title: (await getTranslations({ locale, namespace: "vn.now" }))("title") };
}

const REGIONS = ["bac", "trung", "nam"] as const;
const DAY_BREAKS = [1, 5, 10, 25, 50, 100];
const WEEK_BREAKS = [5, 15, 30, 60, 120, 200];

/** Mưa gần đây: chọn một ngày mưa trong 30 ngày qua (bản đồ, theo miền, theo trạm) và tổng 7 ngày của mỗi trạm.
 *  Trạm Việt Nam báo SYNOP 3 giờ/lần; lượng 24 giờ có ở bản tin 12Z (19:00 giờ Việt Nam), nên đơn vị là ngày mưa. */
export default async function VnNow({ params, searchParams }:
  { params: Promise<{ locale: string }>; searchParams: Promise<{ day?: string; view?: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const sp = await searchParams;
  const t = await getTranslations("vn");
  const tn = await getTranslations("vn.now");
  const days = await vnRecentDays(30).catch(() => []);
  const week = sp.view === "week";
  const day = days.find((d) => d.day === sp.day)?.day ?? (days.find((d) => d.n >= 10) ?? days[0])?.day;
  const [obs, totals] = await Promise.all([day ? vnDayObs(day) : Promise.resolve([]), vnWeekTotals(7)]);
  const dmy = (d: string) => fmtDay(d, locale, { weekday: "long", day: "numeric", month: "numeric", year: "numeric" });
  const dm = (d: string) => fmtDay(d, locale, { weekday: "short", day: "numeric", month: "numeric" });
  const secs = (d: string) => Date.parse(`${d}T00:00:00Z`) / 1000;
  const chrono = [...days].reverse();
  const pill = (on: boolean) => `rounded-md px-2 py-1 ${on ? "bg-page font-medium text-ink" : "text-ink-2 hover:bg-page"}`;

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-semibold">{tn("title")}</h1>
        <p className="text-ink-2">{tn("subtitle")}</p>
      </div>
      <div className="flex flex-wrap items-center gap-1 text-sm">
        <span className="text-ink-2">{tn("show")}</span>
        <Link href={{ pathname: "/vn/now", query: day ? { day } : {} }} className={pill(!week)}>{tn("oneDay")}</Link>
        <Link href={{ pathname: "/vn/now", query: { view: "week" } }} className={pill(week)}>{tn("sevenDays")}</Link>
      </div>

      {!days.length ? <p>{t("st.noObs")}</p> : (
        <section className="grid gap-4 lg:grid-cols-3">
          <div className="space-y-2 lg:col-span-2">
            <h2 className="font-medium">{week ? tn("weekTitle") : tn("dayTitle", { day: dmy(day!) })}</h2>
            <RainMap view={VN_VIEW} height={520} stationPath="/vn/station/" breaks={week ? WEEK_BREAKS : DAY_BREAKS}
              points={(week ? totals.filter((r) => r.n > 0).map((r) => ({ ...r, v: r.total_mm, extra: tn("nDays", { n: r.n }) }))
                : obs.map((r) => ({ ...r, v: r.rain_mm, extra: "" }))).map((r) => ({
                id: r.wmo, name: r.name, lat: r.lat, lon: r.lon, v: r.v,
                label: `${fmtNum(r.v, locale)} mm${r.extra ? ` · ${r.extra}` : ""}`,
              }))} />
            <Legend breaks={week ? WEEK_BREAKS : DAY_BREAKS} fmt={(x) => `${fmtNum(x, locale, 0)} mm`}
              title={week ? tn("legendWeek") : tn("legendDay")} />
            <p className="text-xs text-ink-2">{tn("note")}</p>
          </div>
          <div className="space-y-3">
            {!week && (
              <div className="card p-4">
                <h2 className="font-medium">{tn("byRegion")}</h2>
                <table className="mt-2 w-full text-sm [&_td]:pr-3 [&_th]:pr-3">
                  <thead className="text-left text-ink-2">
                    <tr><th className="font-normal" /><th className="font-normal">{tn("mean")}</th>
                      <th className="font-normal">{tn("max")}</th><th className="font-normal">{tn("wet")}</th></tr>
                  </thead>
                  <tbody>
                    {REGIONS.map((g) => {
                      const rs = obs.filter((r) => r.region === g);
                      return (
                        <tr key={g} className="border-t border-line">
                          <td className="py-1">{t(`region.${g}`)}</td>
                          <td>{rs.length ? `${fmtNum(rs.reduce((a, r) => a + r.rain_mm, 0) / rs.length, locale)} mm` : "—"}</td>
                          <td>{rs.length ? `${fmtNum(Math.max(...rs.map((r) => r.rain_mm)), locale)} mm` : "—"}</td>
                          <td>{rs.filter((r) => r.rain_mm >= 1).length}/{rs.length}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            <div className="card p-4">
              <h2 className="font-medium">{tn("pickDay")}</h2>
              <div className="mt-2 flex flex-wrap gap-1 text-xs">
                {days.slice(0, 14).map((d) => (
                  <Link key={d.day} href={{ pathname: "/vn/now", query: { day: d.day } }} className={pill(!week && d.day === day)}>
                    {dm(d.day)}
                  </Link>
                ))}
              </div>
            </div>
          </div>
        </section>
      )}

      <section className="grid gap-4 lg:grid-cols-2">
        <div className="card p-4">
          <h2 className="font-medium">{tn("stripTitle")}</h2>
          <p className="text-xs text-ink-2">{tn("stripNote")}</p>
          {chrono.length > 0 && <div className="mt-2"><Bars x={chrono.map((d) => secs(d.day))} y={chrono.map((d) => d.mean_mm)} shifted daily height={180} /></div>}
        </div>
        <div className="card overflow-x-auto p-4">
          <h2 className="font-medium">{week ? tn("weekTable") : tn("dayTable")}</h2>
          <table className="mt-2 w-full text-sm [&_td]:pr-3 [&_th]:pr-3">
            <thead className="text-left text-ink-2">
              <tr><th className="font-normal">{t("station")}</th><th className="hidden font-normal sm:table-cell">{t("regionCol")}</th>
                <th className="font-normal">{tn("amount")}</th></tr>
            </thead>
            <tbody>
              {(week ? totals.filter((r) => r.n > 0).map((r) => ({ ...r, v: r.total_mm })) : obs.map((r) => ({ ...r, v: r.rain_mm })))
                .slice(0, 15).map((r) => (
                  <tr key={r.wmo} className="border-t border-line">
                    <td className="py-1"><Link href={`/vn/station/${r.wmo}`} className="text-accent hover:underline">{r.name}</Link></td>
                    <td className="hidden text-ink-2 sm:table-cell">{t(`region.${r.region}`)}</td>
                    <td className="font-medium">{fmtNum(r.v, locale)} mm</td>
                  </tr>
                ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
