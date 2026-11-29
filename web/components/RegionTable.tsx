"use client";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { bin, fmtDay, fmtPct, PROB_BREAKS, SEQ } from "@/lib/format";
import type { RegionFc } from "@/lib/queries";

const REGIONS = ["north", "west", "central", "east", "south"] as const;
const LEVELS = [["p_ge_1", "th1"], ["p_ge_10", "th10"], ["p_ge_25", "th25"]] as const;

/** Bảng vùng × ngày (cal-region): chọn mức mưa (≥ 1 / 10 / 25 mm); ô tô màu theo thang xác suất chung. Mặc định mưa vừa. */
export default function RegionTable({ rows }: { rows: RegionFc[] }) {
  const t = useTranslations("region");
  const locale = useLocale();
  const [lv, setLv] = useState<(typeof LEVELS)[number][0]>("p_ge_10");
  const days = [...new Set(rows.map((r) => r.target_day_sgt))].sort();
  const cell = new Map(rows.map((r) => [`${r.region}|${r.target_day_sgt}`, r]));
  return (
    <section className="card space-y-3 p-4">
      <div>
        <h2 className="font-medium">{t("title")}</h2>
        <p className="text-sm text-ink-2">{t("note")}</p>
      </div>
      <div role="radiogroup" aria-label={t("show")} className="flex flex-wrap gap-2">
        {LEVELS.map(([k, label]) => (
          <button key={k} type="button" role="radio" aria-checked={lv === k} onClick={() => setLv(k)}
            className={`rounded-full border px-3 py-1 text-sm ${lv === k ? "border-[var(--series-1)] bg-[var(--series-1)] text-white" : "border-line"}`}>
            {t(label)}
          </button>
        ))}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-ink-2">
            <tr>
              <th className="py-1 pr-3 text-left font-normal" />
              {days.map((d) => (
                <th key={d} className="px-1 text-center font-normal whitespace-nowrap">
                  {fmtDay(d, locale, { weekday: "short" })} <span className="text-muted">{fmtDay(d, locale, { day: "numeric", month: "numeric" })}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {REGIONS.map((r) => (
              <tr key={r} className="border-t border-line">
                <th scope="row" className="py-1.5 pr-3 text-left font-medium whitespace-nowrap">{t(`region.${r}`)}</th>
                {days.map((d) => {
                  const c = cell.get(`${r}|${d}`);
                  const p = c?.[lv];
                  const i = p == null ? -1 : bin(p, PROB_BREAKS);
                  return (
                    <td key={d} className="px-1 py-1 text-center">
                      {p == null ? "–" : (
                        <span className="inline-block min-w-[3.2rem] rounded-md px-1.5 py-0.5 font-medium"
                          style={{ background: SEQ[i], color: i >= SEQ.length / 2 ? "#fff" : "var(--ink)" }}>
                          {fmtPct(p, locale)}
                        </span>
                      )}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
