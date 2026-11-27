import { getLocale, getTranslations } from "next-intl/server";
import { fmtDay, fmtNum, fmtPct } from "@/lib/format";
import type { ClimMonth } from "@/lib/queries";

/** Bảng khí hậu 12 tháng của một trạm (kiểu tab "Climatology" của WMO) + tháng này so với trung bình. */
export default async function ClimateTable({ rows, mtd }: { rows: ClimMonth[]; mtd?: { mm: number | null; n: number } }) {
  const locale = await getLocale();
  const t = await getTranslations("climate");
  const nowMonth = Number(new Intl.DateTimeFormat("en", { month: "numeric", timeZone: "Asia/Singapore" }).format(new Date()));
  const monthName = (m: number) => new Intl.DateTimeFormat(locale, { month: "short", timeZone: "UTC" }).format(new Date(Date.UTC(2020, m - 1, 1)));
  const max = Math.max(1, ...rows.map((r) => r.avg_mm));
  const cur = rows.find((r) => r.month === nowMonth);
  const y0 = Math.min(...rows.map((r) => r.y0)), y1 = Math.max(...rows.map((r) => r.y1));
  return (
    <div className="space-y-3">
      <p className="text-sm text-ink-2">{t("note", { from: y0, to: y1 })}</p>
      {cur && mtd?.mm != null && (
        <p className="text-sm">{t("thisMonth", { mm: fmtNum(mtd.mm, locale), pct: fmtPct(mtd.mm / cur.avg_mm, locale) })}</p>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-ink-2">
            <tr>
              <th className="py-1 pr-3">{t("month")}</th><th className="pr-3">{t("avg")}</th><th className="pr-3">{t("wetDays")}</th>
              <th className="pr-3">{t("heavyDays")}</th><th>{t("record")}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.month} className={`border-t border-line ${r.month === nowMonth ? "font-medium" : ""}`}>
                <td className="py-1 pr-3 whitespace-nowrap">{monthName(r.month)}{r.month === nowMonth && " ●"}</td>
                <td className="pr-3">
                  <div className="flex items-center gap-2">
                    <span className="inline-block h-2 rounded" style={{ width: `${(r.avg_mm / max) * 6}rem`, background: "var(--series-1)" }} />
                    <span className="whitespace-nowrap">{fmtNum(r.avg_mm, locale, 0)} mm</span>
                  </div>
                </td>
                <td className="pr-3">{fmtNum(r.wet, locale, 0)}</td>
                <td className="pr-3">{fmtNum(r.heavy, locale, 0)}</td>
                <td className="whitespace-nowrap">
                  {r.rec_mm != null && r.rec_day ? <>{fmtNum(r.rec_mm, locale, 0)} mm · {fmtDay(r.rec_day, locale, { day: "numeric", month: "numeric", year: "numeric" })}</> : "–"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
