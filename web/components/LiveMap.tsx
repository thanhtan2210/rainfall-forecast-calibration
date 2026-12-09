"use client";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useMemo, useState } from "react";
import Legend from "@/components/Legend";
import RainMap, { type MapPoint } from "@/components/RainMap";
import { Link } from "@/i18n/navigation";
import { fmtNum, fmtTime } from "@/lib/format";
import type { Alert, Latest } from "@/lib/queries";

export type Win = "rain_5min" | "rain_1h" | "rain_3h" | "rain_today";
const WINS: Win[] = ["rain_5min", "rain_1h", "rain_3h", "rain_today"];
const KEY: Record<Win, string> = { rain_5min: "rain5", rain_1h: "rain1h", rain_3h: "rain3h", rain_today: "rainToday" };
// ngưỡng màu theo độ dài cửa sổ (mm)
const BREAKS: Record<Win, number[]> = {
  rain_5min: [0.1, 0.5, 1, 2, 4, 8], rain_1h: [0.2, 1, 2.5, 5, 10, 20],
  rain_3h: [0.2, 1, 5, 10, 20, 40], rain_today: [0.2, 2, 5, 10, 20, 50],
};

/** Bản đồ mưa hiện tại tự làm mới mỗi 60 giây (/api/live); chọn cửa sổ 5 phút / 1 giờ / 3 giờ / từ 00:00. */
export default function LiveMap({ initial, initialAlerts, height = 460, fixedWin, showTop = false }:
  { initial: Latest[]; initialAlerts: Alert[]; height?: number; fixedWin?: Win; showTop?: boolean }) {
  const t = useTranslations("common");
  const tn = useTranslations("now");
  const locale = useLocale();
  const [rows, setRows] = useState(initial);
  const [alerts, setAlerts] = useState(initialAlerts);
  const [win, setWin] = useState<Win>(fixedWin ?? "rain_1h");
  useEffect(() => {
    const id = setInterval(async () => {
      try {
        const r = await fetch("/api/live", { cache: "no-store" });
        if (r.ok) {
          const j = await r.json();
          setRows(j.latest);
          setAlerts(j.alerts);
        }
      } catch {
        /* giữ dữ liệu cũ, lần sau thử lại */
      }
    }, 60_000);
    return () => clearInterval(id);
  }, []);
  const ring = useMemo(() => {
    const m = new Map<string, "heavy" | "very_heavy">();
    for (const a of alerts) if (a.active && (a.level === "very_heavy" || !m.has(a.station_id))) m.set(a.station_id, a.level);
    return m;
  }, [alerts]);
  const points: MapPoint[] = useMemo(() => rows.map((r) => ({
    id: r.station_id, name: r.station_name, lat: r.lat, lon: r.lon, v: r.stale ? null : r[win],
    label: r.stale ? t("stale") : `${t(KEY[win])}: ${fmtNum(r[win], locale)} mm · ${fmtTime(r.event_time, locale)}`,
    ring: ring.get(r.station_id) ?? null, muted: r.stale,
  })), [rows, win, ring, t, locale]);
  const newest = rows.reduce((a, r) => (r.event_time > a ? r.event_time : a), "");
  const top = [...rows].filter((r) => !r.stale && r[win] > 0).sort((a, b) => b[win] - a[win]).slice(0, 8);
  return (
    <div className="space-y-2">
      {!fixedWin && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-ink-2">{tn("window")}:</span>
          {WINS.map((w) => (
            <button key={w} onClick={() => setWin(w)} aria-pressed={w === win}
              className={`rounded-md border px-2 py-1 ${w === win ? "border-accent font-medium text-ink" : "border-line text-ink-2"}`}>
              {t(KEY[w])}
            </button>
          ))}
          <span className="ml-auto text-xs text-muted">
            {newest && t("updated", { time: fmtTime(newest, locale) })} · {tn("autoRefresh")}
          </span>
        </div>
      )}
      <RainMap points={points} breaks={BREAKS[win]} height={height} />
      <Legend breaks={BREAKS[win]} fmt={(x) => fmtNum(x, locale)} title={`${t(KEY[win])} (mm)`}
        extras={[{ color: "#ec835a", label: t("heavy"), ring: true }, { color: "#d03b3b", label: t("very_heavy"), ring: true },
          { color: "#c3c2b7", label: t("stale") }]} />
      {showTop && top.length > 0 && (
        <table className="w-full text-sm">
          <caption className="pb-1 text-left font-medium">{tn("top")}</caption>
          <tbody>
            {top.map((r) => (
              <tr key={r.station_id} className="border-t border-line">
                <td className="py-1"><Link className="hover:underline" href={`/station/${r.station_id}`}>{r.station_name}</Link></td>
                <td className="py-1 text-right">{fmtNum(r[win], locale)} mm</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
