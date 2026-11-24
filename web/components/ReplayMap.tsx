"use client";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useMemo, useRef, useState } from "react";
import Legend from "@/components/Legend";
import RainMap, { type MapPoint } from "@/components/RainMap";
import { fmtNum, fmtTime } from "@/lib/format";

type Data = { times: string[]; stations: { station_id: string; station_name: string; lat: number; lon: number; v: (number | null)[] }[] };
const BREAKS = [0.1, 0.5, 1, 2, 4, 8]; // mm / 5 phút

/** Phát lại mưa 5 phút 1–6 giờ qua như radar: thanh trượt thời gian, nút phát / dừng (mỗi khung 0,5 giây). */
export default function ReplayMap({ height = 460 }: { height?: number }) {
  const t = useTranslations("replay");
  const tc = useTranslations("common");
  const locale = useLocale();
  const [hours, setHours] = useState(3);
  const [data, setData] = useState<Data | null>(null);
  const [i, setI] = useState(0);
  const [playing, setPlaying] = useState(false);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    let off = false;
    setData(null);
    fetch(`/api/replay?h=${hours}`, { cache: "no-store" }).then((r) => r.json()).then((d: Data) => {
      if (off) return;
      setData(d);
      setI(d.times.length - 1);
    }).catch(() => {});
    return () => { off = true; };
  }, [hours]);

  useEffect(() => {
    if (!playing || !data) return;
    timer.current = setInterval(() => setI((k) => (k + 1 >= data.times.length ? 0 : k + 1)), 500);
    return () => { if (timer.current) clearInterval(timer.current); };
  }, [playing, data]);

  const points: MapPoint[] = useMemo(() => (data ? data.stations.map((s) => ({
    id: s.station_id, name: s.station_name, lat: s.lat, lon: s.lon, v: s.v[i],
    label: `${fmtNum(s.v[i], locale)} mm / 5′ · ${fmtTime(data.times[i], locale, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" })}`,
  })) : []), [data, i, locale]);
  const n = data?.times.length ?? 0;
  const wet = data ? data.stations.filter((s) => (s.v[i] ?? 0) > 0).length : 0;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <button onClick={() => setPlaying((p) => !p)} disabled={!n}
          className="min-w-24 rounded-md border border-accent px-3 py-1 font-medium disabled:opacity-40" aria-pressed={playing}>
          {playing ? `❚❚ ${t("pause")}` : `▶ ${t("play")}`}
        </button>
        {[1, 3, 6].map((h) => (
          <button key={h} onClick={() => { setPlaying(false); setHours(h); }} aria-pressed={h === hours}
            className={`rounded-md border px-2 py-1 ${h === hours ? "border-accent font-medium" : "border-line text-ink-2"}`}>
            {t("hours", { n: h })}
          </button>
        ))}
        <span className="ml-auto text-lg font-semibold tabular-nums">
          {n ? fmtTime(data!.times[i], locale, { hour: "2-digit", minute: "2-digit", hourCycle: "h23" }) : "…"}
        </span>
        <span className="text-xs text-ink-2">{n ? t("wetStations", { n: wet }) : ""}</span>
      </div>
      <input type="range" min={0} max={Math.max(0, n - 1)} value={i} disabled={!n} aria-label={t("slider")}
        onChange={(e) => { setPlaying(false); setI(Number(e.target.value)); }} className="w-full accent-[var(--series-1)]" />
      <RainMap points={points} breaks={BREAKS} height={height} />
      <Legend breaks={BREAKS} fmt={(x) => fmtNum(x, locale)} title={`${tc("rain5")} (mm)`} />
    </div>
  );
}
