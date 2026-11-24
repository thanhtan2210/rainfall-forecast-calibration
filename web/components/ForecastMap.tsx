"use client";
import { useLocale, useTranslations } from "next-intl";
import { useMemo, useState } from "react";
import Legend from "@/components/Legend";
import RainMap, { type MapPoint } from "@/components/RainMap";
import { fmtDay, fmtNum, fmtPct, PROB_BREAKS } from "@/lib/format";
import type { Fc } from "@/lib/queries";

type Measure = "p_ge_1" | "p_ge_10" | "p_ge_25" | "pred_mm";
const MEASURES: Measure[] = ["p_ge_1", "p_ge_10", "p_ge_25", "pred_mm"];
const MM = [1, 2.5, 5, 10, 15, 25];

/** Bản đồ dự báo: chọn ngày mục tiêu (+1…+7) và đại lượng (P ≥ 1 / 10 / 25 mm hoặc lượng mưa kỳ vọng). */
export default function ForecastMap({ rows }: { rows: Fc[] }) {
  const t = useTranslations("forecast");
  const tc = useTranslations("common");
  const locale = useLocale();
  const leads = [...new Set(rows.map((r) => r.lead_d))].sort((a, b) => a - b);
  const [lead, setLead] = useState(leads[0] ?? 1);
  const [m, setM] = useState<Measure>("p_ge_1");
  const sel = rows.filter((r) => r.lead_d === lead);
  const isP = m !== "pred_mm";
  const label = (x: Measure) => (x === "pred_mm" ? tc("amount") : `${tc("probability")} ${tc(x === "p_ge_1" ? "ge1" : x === "p_ge_10" ? "ge10" : "ge25")}`);
  const points: MapPoint[] = useMemo(() => sel.map((r) => ({
    id: r.station_id, name: r.station_name, lat: r.lat, lon: r.lon, v: r[m],
    label: `${tc("ge1")}: ${fmtPct(r.p_ge_1, locale)}` + (r.p_ge_10 != null ? ` · ${tc("ge10")}: ${fmtPct(r.p_ge_10, locale)}` : "")
      + (r.p_ge_25 != null ? ` · ${tc("ge25")}: ${fmtPct(r.p_ge_25, locale)}` : "") + `<br/>~${fmtNum(r.pred_mm, locale)} mm`
      + (r.confidence === "low" ? ` · ${tc("lowConfidence")}` : ""),
    muted: !r.station_active,
  })), [sel, m, tc, locale]);
  const day = sel[0]?.target_day_sgt;
  const low = sel.some((r) => r.confidence === "low");
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-ink-2">{t("day")}:</span>
        {leads.map((l) => {
          const d = rows.find((r) => r.lead_d === l)?.target_day_sgt;
          return (
            <button key={l} onClick={() => setLead(l)} aria-pressed={l === lead}
              className={`rounded-md border px-2 py-1 ${l === lead ? "border-accent font-medium" : "border-line text-ink-2"}`}>
              {d ? fmtDay(d, locale) : t("lead", { n: l })}
            </button>
          );
        })}
      </div>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-ink-2">{t("measure")}:</span>
        {MEASURES.map((x) => (
          <button key={x} onClick={() => setM(x)} aria-pressed={x === m}
            disabled={x !== "pred_mm" && x !== "p_ge_1" && sel.every((r) => r[x] == null)}
            className={`rounded-md border px-2 py-1 disabled:opacity-40 ${x === m ? "border-accent font-medium" : "border-line text-ink-2"}`}>
            {label(x)}
          </button>
        ))}
      </div>
      {low && <p className="text-sm" style={{ color: "var(--ink-2)" }}>ⓘ {t("lowNote")}</p>}
      <RainMap points={points} breaks={isP ? PROB_BREAKS : MM} height={520} />
      <Legend breaks={isP ? PROB_BREAKS : MM} fmt={(x) => (isP ? fmtPct(x, locale) : fmtNum(x, locale))}
        title={`${label(m)}${day ? " · " + fmtDay(day, locale, { weekday: "long", day: "numeric", month: "numeric" }) : ""}`} />
    </div>
  );
}
