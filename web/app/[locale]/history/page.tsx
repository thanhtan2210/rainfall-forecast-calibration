import { getTranslations, setRequestLocale } from "next-intl/server";
import CalendarHeat from "@/components/CalendarHeat";
import Legend from "@/components/Legend";
import MonthlyChart from "@/components/MonthlyChart";
import RainMap from "@/components/RainMap";
import { Link } from "@/i18n/navigation";
import { fmtDay, fmtNum, fmtPct } from "@/lib/format";
import { historyMonthly, historyYears, islandDays, stations, stationYear, wettestDays } from "@/lib/queries";

export const revalidate = 3600;

export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  return { title: (await getTranslations({ locale, namespace: "history" }))("title") };
}

const YEAR_BREAKS = [1500, 2000, 2500, 3000, 3500, 4000];

export default async function HistoryPage({ params, searchParams }:
  { params: Promise<{ locale: string }>; searchParams: Promise<{ scope?: string; year?: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const sp = await searchParams;
  const t = await getTranslations("history");
  const tc = await getTranslations("common");
  const [years, st] = await Promise.all([historyYears(), stations()]);
  const year = Number(sp.year) || years[0]?.year || new Date().getFullYear();
  const scope = sp.scope && (sp.scope === "island" || /^c:\d$/.test(sp.scope) || st.some((s) => s.station_id === sp.scope)) ? sp.scope : "island";
  const [monthly, byStation, wettest, island] = await Promise.all([historyMonthly(scope), stationYear(year), wettestDays(year), islandDays()]);
  const mNames = Array.from({ length: 12 }, (_, i) => (locale === "vi" ? `T${i + 1}`
    : new Intl.DateTimeFormat(locale, { month: "short", timeZone: "UTC" }).format(new Date(Date.UTC(2020, i, 1)))));
  const yr = mNames.map((_, i) => monthly.find((r) => r.year === year && r.month === i + 1)?.rain_mm ?? null);
  const avg = mNames.map((_, i) => {
    const v = monthly.filter((r) => r.month === i + 1 && r.year !== year);
    return v.length ? v.reduce((a, r) => a + r.rain_mm, 0) / v.length : null;
  });
  const wet = mNames.map((_, i) => monthly.find((r) => r.year === year && r.month === i + 1)?.wet_days ?? null);
  const total = yr.reduce((a: number, v) => a + (v ?? 0), 0);
  // trung bình nhiều năm CÙNG KỲ: chỉ các tháng năm chọn có số liệu (năm đang diễn ra chưa đủ 12 tháng)
  const avgTotal = avg.reduce((a: number, v, i) => a + (yr[i] != null ? v ?? 0 : 0), 0);
  const partial = yr.some((v) => v == null);
  const scopeName = scope === "island" ? t("island") : scope.startsWith("c:") ? tc("cluster", { n: Number(scope.slice(2)) + 1 })
    : st.find((s) => s.station_id === scope)?.station_name ?? scope;
  const sel = "rounded-md border border-line bg-surface px-2 py-1";
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">{t("title")}</h1>
        <p className="text-ink-2">{t("subtitle")}</p>
      </div>
      <form className="flex flex-wrap items-center gap-2 text-sm" method="get">
        <label>{t("scope")}:{" "}
          <select name="scope" defaultValue={scope} className={sel}>
            <option value="island">{t("island")}</option>
            {[0, 1, 2].map((c) => <option key={c} value={`c:${c}`}>{tc("cluster", { n: c + 1 })}</option>)}
            {st.map((s) => <option key={s.station_id} value={s.station_id}>{s.station_name}</option>)}
          </select>
        </label>
        <label>{t("year")}:{" "}
          <select name="year" defaultValue={year} className={sel}>
            {years.map((y) => <option key={y.year} value={y.year}>{y.year}</option>)}
          </select>
        </label>
        <button className="rounded-md border border-accent px-3 py-1 font-medium">OK</button>
      </form>

      <section className="card p-4">
        <h2 className="font-medium">{t("monthly")} — {scopeName}</h2>
        <p className="text-sm text-ink-2">
          {t("total")} {year}: <b>{fmtNum(total, locale, 0)} mm</b> · {t("average")}{partial ? ` (${t("samePeriod")})` : ""}: {fmtNum(avgTotal, locale, 0)} mm
        </p>
        <MonthlyChart months={mNames} year={yr} avg={avg} labels={{ year: t("thisYear", { year }), avg: t("average") }} locale={locale} />
        <div className="mt-3 overflow-x-auto">
          <table className="text-xs">
            <tbody>
              <tr><th className="pr-3 text-left font-normal text-ink-2">{t("wetDays")}</th>
                {wet.map((w, i) => <td key={i} className="px-1.5 text-center">{w == null ? "—" : fmtNum(w, locale, 0)}</td>)}</tr>
              <tr><th />{mNames.map((m) => <td key={m} className="px-1.5 text-center text-muted">{m}</td>)}</tr>
            </tbody>
          </table>
        </div>
      </section>

      <section className="card p-4">
        <h2 className="font-medium">{t("calendar")}</h2>
        <p className="text-sm text-ink-2">{t("calendarNote")}</p>
        <div className="mt-2 overflow-x-auto">
          <div className="min-w-[640px]">
            <CalendarHeat days={island} breaks={[0.5, 2, 5, 10, 20, 40]} locale={locale} monthLabels={mNames} />
          </div>
        </div>
        <Legend breaks={[0.5, 2, 5, 10, 20, 40]} fmt={(x) => fmtNum(x, locale)} title="mm" />
      </section>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="space-y-2">
          <h2 className="font-medium">{t("mapTitle")} {year}{partial ? ` (${t("partialYear")})` : ""}</h2>
          <RainMap height={380} breaks={YEAR_BREAKS} points={byStation.map((s) => ({
            id: s.station_id, name: s.station_name, lat: s.lat, lon: s.lon, v: s.rain_mm,
            label: `${fmtNum(s.rain_mm, locale, 0)} mm · ${t("wetDays")}: ${s.wet_days}` + (s.cluster != null ? ` · ${tc("cluster", { n: s.cluster + 1 })}` : ""),
          }))} />
          <Legend breaks={YEAR_BREAKS} fmt={(x) => fmtNum(x, locale, 0)} title="mm" />
          <p className="text-xs text-muted">{t("clusters")}</p>
        </section>
        <section className="space-y-2">
          <h2 className="font-medium">{t("stationRank")} {year}</h2>
          <table className="w-full text-sm">
            <tbody>
              {byStation.slice(0, 10).map((s, i) => (
                <tr key={s.station_id} className="border-t border-line">
                  <td className="w-6 py-1 text-muted">{i + 1}</td>
                  <td><Link href={`/station/${s.station_id}`} className="hover:underline">{s.station_name}</Link></td>
                  <td className="text-right">{fmtNum(s.rain_mm, locale, 0)} mm</td>
                </tr>
              ))}
            </tbody>
          </table>
          <h2 className="pt-3 font-medium">{t("wettestDays")} {year}</h2>
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-ink-2">
              <tr><th className="py-1">{t("date")}</th><th className="text-right">{t("mean")}</th><th className="text-right">%≥1</th><th className="pl-3">{t("maxStation")}</th></tr>
            </thead>
            <tbody>
              {wettest.map((d) => (
                <tr key={d.day} className="border-t border-line">
                  <td className="py-1 whitespace-nowrap">{fmtDay(d.day, locale, { day: "numeric", month: "numeric", year: "numeric" })}</td>
                  <td className="text-right">{fmtNum(d.mean_mm, locale)} mm</td>
                  <td className="text-right">{fmtPct(d.wet_frac, locale)}</td>
                  <td className="pl-3">{d.station_name ?? d.max_station} ({fmtNum(d.max_mm, locale, 0)} mm)</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
    </div>
  );
}
