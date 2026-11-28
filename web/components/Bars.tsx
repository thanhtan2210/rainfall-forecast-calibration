"use client";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef } from "react";
import uPlot from "uplot";
import "uplot/dist/uPlot.min.css";

/** Biểu đồ cột theo thời gian (uPlot): x = giây epoch, y = mm. Một chuỗi (tiêu đề đặt bên ngoài).
 *  `shifted` = mốc là giờ SGT lưu dạng UTC (obs_hourly, ngày) → định dạng theo UTC; còn lại theo giờ Singapore.
 *  Nhãn trục và dòng giá trị khi rê chuột theo locale (24 giờ). */
/** Vạch chia ở mốc tròn (5′ … 1 ngày … 1 tuần) theo giờ hiển thị (offset giây: SGT = 8 giờ), tối đa ~8 vạch. */
function roundSplits(min: number, max: number, offset: number): number[] {
  const steps = [300, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800, 432000, 604800];
  const step = steps.find((st) => (max - min) / st <= 8) ?? 604800;
  const out: number[] = [];
  for (let v = Math.ceil((min + offset) / step) * step - offset; v <= max; v += step) out.push(v);
  return out;
}

export default function Bars({ x, y, unit = "mm", height = 180, shifted = false, color = "--series-1", daily = false }:
  { x: number[]; y: (number | null)[]; unit?: string; height?: number; shifted?: boolean; color?: string; daily?: boolean }) {
  const el = useRef<HTMLDivElement>(null);
  const locale = useLocale();
  const t = useTranslations("common");
  useEffect(() => {
    if (!el.current) return;
    const css = getComputedStyle(document.documentElement);
    const ink2 = css.getPropertyValue("--ink-2").trim(), grid = css.getPropertyValue("--grid").trim();
    const fill = css.getPropertyValue(color).trim();
    const timeZone = shifted ? "UTC" : "Asia/Singapore";
    const span = x.length ? x[x.length - 1] - x[0] : 0;
    const fDay = new Intl.DateTimeFormat(locale, { timeZone, day: "numeric", month: "numeric" });
    const fHour = new Intl.DateTimeFormat(locale, { timeZone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
    const fFull = new Intl.DateTimeFormat(locale, { timeZone, day: "numeric", month: "numeric", ...(daily ? {} : { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }) });
    const tick = (s: number) => {
      const d = new Date(s * 1000);
      if (daily || span > 3 * 86400) return fDay.format(d);
      const h = fHour.format(d);
      return h === "00:00" && span > 86400 ? fDay.format(d) : h;
    };
    const nf = new Intl.NumberFormat(locale, { maximumFractionDigits: 1 });
    const opts: uPlot.Options = {
      width: el.current.clientWidth, height,
      scales: { x: { time: false }, y: { range: (_u, _min, max) => [0, Math.max(1, max * 1.1)] } },
      axes: [
        { stroke: ink2, grid: { show: false }, ticks: { stroke: grid }, values: (_u, splits) => splits.map(tick), space: 60,
          splits: (_u, _ax, min, max) => roundSplits(min, max, shifted ? 0 : 8 * 3600) },
        { stroke: ink2, grid: { stroke: grid, width: 1 }, ticks: { show: false }, size: 40, values: (_u, v) => v.map((n) => nf.format(n)) },
      ],
      series: [
        { label: daily ? t("day") : t("time"), value: (_u, v) => (v == null ? "—" : fFull.format(new Date(v * 1000))) },
        { label: unit, fill, stroke: fill, width: 0, paths: uPlot.paths.bars!({ size: [0.8, 24], gap: 1 }),
          points: { show: false }, value: (_u, v) => (v == null ? "—" : `${nf.format(v)} ${unit}`) },
      ],
      cursor: { points: { show: false } },
      legend: { show: true, live: true },
      // dòng giá trị chỉ hiện khi rê chuột (lúc khác chỉ là "—", chiếm chỗ vô ích)
      hooks: { setCursor: [(u) => { const lg = u.root.querySelector<HTMLElement>(".u-legend"); if (lg) lg.style.visibility = u.cursor.idx == null ? "hidden" : "visible"; }] },
    };
    const u = new uPlot(opts, [x, y], el.current);
    const lg = u.root.querySelector<HTMLElement>(".u-legend");
    if (lg) lg.style.visibility = "hidden";
    const ro = new ResizeObserver(() => el.current && u.setSize({ width: el.current.clientWidth, height }));
    ro.observe(el.current);
    return () => { ro.disconnect(); u.destroy(); };
  }, [x, y, unit, height, shifted, color, daily, locale, t]);
  return <div ref={el} className="w-full text-xs" />;
}
