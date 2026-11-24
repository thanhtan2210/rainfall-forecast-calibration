import { getLocale, getTranslations } from "next-intl/server";
import WeatherIcon from "@/components/WeatherIcon";
import { forecastState } from "@/lib/story";
import { bin, fmtDay, fmtNum, fmtPct, PROB_BREAKS, SEQ } from "@/lib/format";

export type DayFc = { day: string; p1: number; p10: number | null; p25: number | null; mm: number; low: boolean };

/** Thẻ dự báo theo ngày: xác suất ≥ 1 mm (ô màu theo thang xanh), ≥ 10 / 25 mm, lượng dự kiến; hạn 6–7 ghi độ tin cậy thấp. */
export default async function ForecastCards({ days, caption }: { days: DayFc[]; caption?: string }) {
  const locale = await getLocale();
  const t = await getTranslations("common");
  return (
    <div>
      {caption && <div className="mb-2 text-sm font-medium">{caption}</div>}
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7">
        {days.map((d) => (
          <div key={d.day} className={`card p-3 ${d.low ? "opacity-75" : ""}`}>
            <div className="flex items-center justify-between text-xs text-ink-2">{fmtDay(d.day, locale)}<WeatherIcon state={forecastState(d.p1, d.p10, d.p25)} size={26} /></div>
            <div className="mt-1 flex items-center gap-2">
              <span className="inline-block h-4 w-4 rounded" style={{ background: SEQ[bin(d.p1, PROB_BREAKS)] }} />
              <span className="text-2xl font-semibold">{fmtPct(d.p1, locale)}</span>
            </div>
            <div className="text-xs text-ink-2">{t("ge1")}</div>
            <div className="mt-1 text-xs text-ink-2">
              {d.p10 != null && <>{t("ge10")}: {fmtPct(d.p10, locale)}<br /></>}
              {d.p25 != null && <>{t("ge25")}: {fmtPct(d.p25, locale)}<br /></>}
              ~{fmtNum(d.mm, locale)} mm
            </div>
            {d.low && <div className="mt-1 text-[11px] text-muted">{t("lowConfidence")}</div>}
          </div>
        ))}
      </div>
    </div>
  );
}
