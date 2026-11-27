import { getLocale, getTranslations } from "next-intl/server";
import WeatherIcon from "@/components/WeatherIcon";
import { Link } from "@/i18n/navigation";
import { bin, fmtDay, fmtNum, fmtPct, PROB_BREAKS, SEQ } from "@/lib/format";
import { narrateDay } from "@/lib/narrative";
import { forecastState } from "@/lib/story";

export type StripDay = { target_day_sgt: string; p_ge_1: number; p_ge_10: number | null; p_ge_25: number | null; pred_mm: number;
  p_clim?: number | null; confidence?: string };
export type Hazard = { level: "heavy" | "very_heavy"; since: string; mm: number };

const sgtTime = (iso: string, locale: string) =>
  new Intl.DateTimeFormat(locale, { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Singapore", hour12: false }).format(new Date(iso));

/** Dải 7 ngày kiểu weather.gov: ô cảnh báo đứng đầu khi có, mỗi ngày một biểu tượng, % mưa và nhãn chữ. */
export default async function ForecastStrip({ days, hazard }: { days: StripDay[]; hazard?: Hazard | null }) {
  const locale = await getLocale();
  const t = await getTranslations("narr");
  const tc = await getTranslations("common");
  return (
    <div className="flex snap-x gap-2 overflow-x-auto pb-1">
      {hazard && (
        <Link href="/alerts" className="flex w-32 shrink-0 snap-start flex-col justify-between rounded-xl p-3 text-white"
          style={{ background: hazard.level === "very_heavy" ? "var(--status-critical)" : "var(--status-serious)" }}>
          <span className="text-xs font-semibold uppercase tracking-wide">⚠ {t("hazard")}</span>
          <span className="text-lg font-semibold leading-tight">{tc(hazard.level)}</span>
          <span className="text-xs opacity-90">{t("hazardSince", { time: sgtTime(hazard.since, locale) })} · {fmtNum(hazard.mm, locale)} mm</span>
          <span className="text-xs underline">{t("hazardMore")} →</span>
        </Link>
      )}
      {days.map((d) => {
        const n = narrateDay(d);
        return (
          <div key={d.target_day_sgt} className={`card flex w-32 shrink-0 snap-start flex-col items-center p-3 text-center ${n.low ? "opacity-70" : ""}`}>
            <span className="text-xs font-medium">{fmtDay(d.target_day_sgt, locale, { weekday: "short" })}</span>
            <span className="text-[11px] text-muted">{fmtDay(d.target_day_sgt, locale, { day: "numeric", month: "numeric" })}</span>
            <WeatherIcon state={forecastState(d.p_ge_1, d.p_ge_10, d.p_ge_25)} size={40} />
            <span className="mt-1 flex items-center gap-1 text-xl font-semibold">
              <span className="inline-block h-3 w-3 rounded" style={{ background: SEQ[bin(d.p_ge_1, PROB_BREAKS)] }} />
              {fmtPct(d.p_ge_1, locale)}
            </span>
            <span className="mt-0.5 min-h-[2.2em] text-xs leading-tight text-ink-2">{t(`cat.${n.cat}`)}</span>
            {d.p_ge_10 != null && <span className="text-[11px] text-muted">{tc("ge10")}: {fmtPct(d.p_ge_10, locale)}</span>}
            {n.low && <span className="text-[10px] text-muted">{tc("lowConfidence")}</span>}
          </div>
        );
      })}
    </div>
  );
}

const todaySgt = () => new Date(Date.now() + 8 * 3_600_000).toISOString().slice(0, 10);

/** Dự báo chi tiết kiểu "Detailed Forecast": mỗi ngày một đoạn văn tự sinh. */
export async function DetailedForecast({ days }: { days: StripDay[] }) {
  const locale = await getLocale();
  const t = await getTranslations("narr");
  const tc = await getTranslations("common");
  const pct = (p: number) => fmtPct(p, locale);
  return (
    <dl className="divide-y divide-line">
      {days.map((d) => {
        const n = narrateDay(d);
        const rel = Math.round((Date.parse(d.target_day_sgt) - Date.parse(todaySgt())) / 86_400_000);
        const name = rel === 0 ? tc("today") : rel === 1 ? tc("tomorrow") : fmtDay(d.target_day_sgt, locale, { weekday: "long", day: "numeric", month: "numeric" });
        return (
          <div key={d.target_day_sgt} className="grid gap-1 py-2 sm:grid-cols-[10rem_1fr]">
            <dt className="font-semibold">{name}</dt>
            <dd className="text-sm text-ink-2">
              {t("sentence", { cat: t(`cat.${n.cat}`), p1: pct(n.p1) })}
              {n.p10 != null && n.p10 >= 0.05 && t("p10", { p10: pct(n.p10) })}
              {n.p25 != null && n.p25 >= 0.05 && t("p25", { p25: pct(n.p25) })}
              {t("amount", { mm: fmtNum(n.mm, locale) })}
              {n.vs && n.clim != null && t(`vs.${n.vs}`, { clim: pct(n.clim) })}
              {n.low && t("low")}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}
