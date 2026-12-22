import { getTranslations, setRequestLocale } from "next-intl/server";
import CalendarHeat from "@/components/CalendarHeat";
import Legend from "@/components/Legend";
import MonthlyChart from "@/components/MonthlyChart";
import RainMap, { VN_VIEW } from "@/components/RainMap";
import { Link } from "@/i18n/navigation";
import { fmtDay, fmtNum, MM_BREAKS } from "@/lib/format";
import { vnDailyMean, vnMonthly, vnStationYear, vnWettest, vnYears } from "@/lib/queries_vn";
import { query } from "@/lib/db";

export const revalidate = 3600;

export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  return { title: (await getTranslations({ locale, namespace: "vn.hist" }))("title") };
}

const REGIONS = ["bac", "trung", "nam"] as const;
const YEAR_BREAKS = [1200, 1600, 2000, 2500, 3000, 3500];
const MIN_DAYS = 180;   // trạm có ít ngày báo hơn: tổng quy đổi kém tin cậy, không lên bản đồ

/** Lịch sử mưa Việt Nam từ số đo SYNOP (2024 →): mưa theo tháng so với trung bình các năm, lịch nhiệt từng ngày,
 *  tổng năm theo trạm (bản đồ + xếp hạng), những ngày mưa lớn nhất. Phạm vi: cả nước, một miền hoặc một trạm. */
export default async function VnHistory({ params, searchParams }:
  { params: Promise<{ locale: string }>; searchParams: Promise<{ scope?: string; year?: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const sp = await searchParams;
  const t = await getTranslations("vn");
  const th = await getTranslations("vn.hist");
  const [years, st] = await Promise.all([
    vnYears().catch(() => []),
    query<{ wmo: string; name: string }>("SELECT wmo, name FROM serving_vn.station ORDER BY name").catch(() => []),
  ]);
  const year = years.find((y) => y.year === Number(sp.year))?.year ?? years[0]?.year ?? new Date().getFullYear();
  const scope = sp.scope && (["all", ...REGIONS].includes(sp.scope) || st.some((s) => s.wmo === sp.scope)) ? sp.scope : "all";
  const [monthly, byStation, wettest, daily] = await Promise.all([vnMonthly(scope), vnStationYear(year), vnWettest(year), vnDailyMean(scope)]);
  const mNames = Array.from({ length: 12 }, (_, i) => (locale === "vi" ? `T${i + 1}`
    : new Intl.DateTimeFormat(locale, { month: "short", timeZone: "UTC" }).format(new Date(Date.UTC(2020, i, 1)))));
  const yr = mNames.map((_, i) => monthly.find((r) => r.year === year && r.month === i + 1)?.rain_mm ?? null);
  const avg = mNames.map((_, i) => {
    const v = monthly.filter((r) => r.month === i + 1 && r.year !== year);
    return v.length ? v.reduce((a, r) => a + r.rain_mm, 0) / v.length : null;
  });
  const wet = mNames.map((_, i) => monthly.find((r) => r.year === year && r.month === i + 1)?.wet_days ?? null);
  const total = yr.reduce((a: number, v) => a + (v ?? 0), 0);
  const avgTotal = avg.reduce((a: number, v, i) => a + (yr[i] != null ? v ?? 0 : 0), 0);
  const hasAvg = avg.some((v, i) => v != null && yr[i] != null);
  const scopeName = scope === "all" ? th("all") : (REGIONS as readonly string[]).includes(scope) ? t(`region.${scope}`)
    : st.find((s) => s.wmo === scope)?.name ?? scope;
  const full = byStation.filter((r) => r.n >= MIN_DAYS);
  const dmy = (d: string) => fmtDay(d, locale, { day: "numeric", month: "numeric", year: "numeric" });
  const sel = "rounded-md border border-line bg-surface px-2 py-1";

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">{th("title")}</h1>
        <p className="text-ink-2">{th("subtitle")}</p>
      </div>
      <form className="flex flex-wrap items-center gap-2 text-sm" method="get">
        <label>{th("scope")}:{" "}
          <select name="scope" defaultValue={scope} className={sel}>
            <option value="all">{th("all")}</option>
            {REGIONS.map((g) => <option key={g} value={g}>{t(`region.${g}`)}</option>)}
            {st.map((s) => <option key={s.wmo} value={s.wmo}>{s.name}</option>)}
          </select>
        </label>
        <label>{th("year")}:{" "}
          <select name="year" defaultValue={year} className={sel}>
            {years.map((y) => <option key={y.year} value={y.year}>{y.year}</option>)}
          </select>
        </label>
        <button className="rounded-md border border-accent px-3 py-1 font-medium">OK</button>
      </form>

      <section className="card p-4">
        <h2 className="font-medium">{th("monthly")} — {scopeName}</h2>
        <p className="text-sm text-ink-2">
          {th("total", { year })}: <b>{fmtNum(total, locale, 0)} mm</b>
          {hasAvg && <> · {th("avgSame")}: {fmtNum(avgTotal, locale, 0)} mm</>}
        </p>
        <MonthlyChart months={mNames} year={yr} avg={avg} labels={{ year: th("thisYear", { year }), avg: th("avgYears") }} locale={locale} />
        <div className="mt-3 overflow-x-auto">
          <table className="text-xs">
            <tbody>
              <tr><th className="pr-3 text-left font-normal text-ink-2">{th("wetDays")}</th>
                {wet.map((w, i) => <td key={i} className="px-1.5 text-center">{w == null ? "—" : fmtNum(w, locale, 0)}</td>)}</tr>
              <tr><th />{mNames.map((m) => <td key={m} className="px-1.5 text-center text-muted">{m}</td>)}</tr>
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-xs text-ink-2">{th("monthlyNote")}</p>
      </section>

      <section className="card p-4">
        <h2 className="font-medium">{th("calendar")} — {scopeName}</h2>
        <p className="text-xs text-ink-2">{th("calendarNote")}</p>
        <div className="mt-2"><CalendarHeat days={daily} breaks={MM_BREAKS} locale={locale} monthLabels={mNames} /></div>
        <Legend breaks={MM_BREAKS} fmt={(x) => `${fmtNum(x, locale)} mm`} title={th("calendarLegend")} />
      </section>

      <section className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-2">
          <h2 className="font-medium">{th("mapTitle", { year })}</h2>
          <RainMap view={VN_VIEW} height={460} stationPath="/vn/station/" breaks={YEAR_BREAKS}
            points={full.map((r) => ({ id: r.wmo, name: r.name, lat: r.lat, lon: r.lon, v: r.total_mm,
              label: `${fmtNum(r.total_mm, locale, 0)} mm · ${th("nDays", { n: r.n })}` }))} />
          <Legend breaks={YEAR_BREAKS} fmt={(x) => `${fmtNum(x, locale, 0)}`} title={th("mapLegend")} />
          <p className="text-xs text-ink-2">{th("mapNote")}</p>
        </div>
        <div className="card overflow-x-auto p-4">
          <h2 className="font-medium">{th("rank", { year })}</h2>
          <table className="mt-2 w-full text-sm [&_td]:pr-3 [&_th]:pr-3">
            <thead className="text-left text-ink-2">
              <tr><th className="font-normal">#</th><th className="font-normal">{t("station")}</th>
                <th className="font-normal">{th("totalCol")}</th><th className="font-normal">{th("maxCol")}</th>
                <th className="font-normal">{th("daysCol")}</th></tr>
            </thead>
            <tbody>
              {byStation.map((r, i) => (
                <tr key={r.wmo} className={`border-t border-line ${r.n < MIN_DAYS ? "text-ink-2" : ""}`}>
                  <td className="py-1">{i + 1}</td>
                  <td><Link href={`/vn/station/${r.wmo}`} className="text-accent hover:underline">{r.name}</Link></td>
                  <td className="font-medium">{fmtNum(r.total_mm, locale, 0)} mm</td>
                  <td>{fmtNum(r.max_mm, locale)} mm</td><td>{r.n}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card overflow-x-auto p-4">
        <h2 className="font-medium">{th("wettest", { year })}</h2>
        <table className="mt-2 w-full text-sm [&_td]:pr-3 [&_th]:pr-3">
          <thead className="text-left text-ink-2">
            <tr><th className="font-normal">{th("date")}</th><th className="font-normal">{t("station")}</th>
              <th className="hidden font-normal sm:table-cell">{t("regionCol")}</th><th className="font-normal">{th("amount")}</th></tr>
          </thead>
          <tbody>
            {wettest.map((r) => (
              <tr key={`${r.wmo}-${r.day}`} className="border-t border-line">
                <td className="py-1">{dmy(r.day)}</td>
                <td><Link href={`/vn/station/${r.wmo}`} className="text-accent hover:underline">{r.name}</Link></td>
                <td className="hidden sm:table-cell">{t(`region.${r.region}`)}</td>
                <td className="font-medium">{fmtNum(r.rain_mm, locale)} mm</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
