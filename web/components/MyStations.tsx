"use client";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import WeatherIcon from "@/components/WeatherIcon";
import { Link } from "@/i18n/navigation";
import { fmtDay, fmtNum, fmtPct } from "@/lib/format";
import { onMyChange, readMy, toggleMy } from "@/lib/mystations";
import type { MyStation } from "@/lib/queries";
import { forecastState } from "@/lib/story";

/** Khối "Trạm của tôi" ở trang chủ: các trạm người xem đã ghim (localStorage), mưa hiện tại + 3 ngày tới, làm mới mỗi phút. */
export default function MyStations() {
  const t = useTranslations("my");
  const tc = useTranslations("common");
  const locale = useLocale();
  const [ids, setIds] = useState<string[] | null>(null);
  const [rows, setRows] = useState<MyStation[]>([]);

  useEffect(() => { setIds(readMy()); return onMyChange(() => setIds(readMy())); }, []);
  useEffect(() => {
    if (!ids?.length) { setRows([]); return; }
    let live = true;
    const load = () => fetch(`/api/my?ids=${ids.join(",")}`).then((r) => r.json()).then((d: MyStation[]) => {
      if (live) setRows(ids.map((id) => d.find((r) => r.station_id === id)).filter((r): r is MyStation => !!r));
    }).catch(() => {});
    load();
    const h = setInterval(load, 60_000);
    return () => { live = false; clearInterval(h); };
  }, [ids]);

  if (ids === null) return null;                                    // chưa đọc localStorage (tránh lệch khi hydrate)
  return (
    <div className="card p-4">
      <h2 className="mb-2 font-medium">☆ {t("title")}</h2>
      {ids.length === 0 ? <p className="text-sm text-ink-2">{t("empty")}</p> : (
        <ul className="space-y-3">
          {rows.map((s) => (
            <li key={s.station_id} className="border-t border-line pt-2 first:border-0 first:pt-0">
              <div className="flex items-baseline justify-between gap-2">
                <Link href={`/station/${s.station_id}`} className="truncate font-medium hover:underline">{s.station_name}</Link>
                <button type="button" onClick={() => toggleMy(s.station_id)} aria-label={t("unpin")} title={t("unpin")}
                  className="text-xs text-muted hover:text-ink">✕</button>
              </div>
              <div className="text-sm text-ink-2">
                {s.stale ? tc("noData") : <>
                  {s.rain_1h && s.rain_1h > 0 ? t("rainingNow", { mm: fmtNum(s.rain_1h, locale) }) : t("dryNow")}
                  {" · "}{t("today", { mm: fmtNum(s.rain_today ?? 0, locale) })}
                </>}
              </div>
              <div className="mt-1 flex gap-3">
                {s.fc.slice(0, 3).map((f) => (
                  <span key={f.day} className="flex items-center gap-1 text-xs">
                    <WeatherIcon state={forecastState(f.p1, f.p10, f.p25)} size={20} />
                    <span className="text-muted">{fmtDay(f.day, locale, { weekday: "short" })}</span>
                    <span className="font-medium">{fmtPct(f.p1, locale)}</span>
                  </span>
                ))}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Nút ghim / bỏ ghim trạm (trang trạm). */
export function PinButton({ id }: { id: string }) {
  const t = useTranslations("my");
  const [on, setOn] = useState<boolean | null>(null);
  useEffect(() => { const f = () => setOn(readMy().includes(id)); f(); return onMyChange(f); }, [id]);
  if (on === null) return null;
  return (
    <button type="button" onClick={() => toggleMy(id)} aria-pressed={on}
      className={`rounded-md border px-3 py-1 text-sm ${on ? "border-accent font-medium" : "border-line text-ink-2 hover:text-ink"}`}>
      {on ? `★ ${t("pinned")}` : `☆ ${t("pin")}`}
    </button>
  );
}
