"use client";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { useRouter } from "@/i18n/navigation";
import { searchStations } from "@/lib/mystations";

type S = { station_id: string; station_name: string };

/** Tìm trạm theo tên khu (Jurong, Bedok…) hoặc mã. Một kết quả + Enter → vào thẳng; nhiều kết quả → danh sách để chọn. */
export default function StationSearch({ stations }: { stations: S[] }) {
  const t = useTranslations("common");
  const router = useRouter();
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const hits = searchStations(stations, q);
  const go = (s?: S) => { if (s) { setQ(""); router.push(`/station/${s.station_id}`); } };
  return (
    <div className="relative">
      <input value={q} placeholder={t("searchArea")} aria-label={t("searchArea")} role="combobox" aria-expanded={hits.length > 0}
        aria-controls="rl-search-list"
        onChange={(e) => { setQ(e.target.value); setSel(0); }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") { e.preventDefault(); setSel((i) => Math.min(i + 1, hits.length - 1)); }
          else if (e.key === "ArrowUp") { e.preventDefault(); setSel((i) => Math.max(i - 1, 0)); }
          else if (e.key === "Enter") go(hits[sel]);
          else if (e.key === "Escape") setQ("");
        }}
        className="w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm outline-none focus:border-accent" />
      {q.trim() && (
        <ul id="rl-search-list" role="listbox" className="absolute z-30 mt-1 max-h-80 w-full overflow-auto rounded-xl border border-line bg-surface p-1 text-sm shadow-lg">
          {hits.length === 0 && <li className="px-3 py-2 text-ink-2">{t("searchNone")}</li>}
          {hits.length > 1 && <li className="px-3 pb-1 pt-1.5 text-xs text-muted">{t("searchMany", { n: hits.length })}</li>}
          {hits.map((s, i) => (
            <li key={s.station_id} role="option" aria-selected={i === sel}>
              <button type="button" onMouseDown={(e) => { e.preventDefault(); go(s); }}
                className={`flex w-full justify-between rounded-md px-3 py-1.5 text-left ${i === sel ? "bg-page" : "hover:bg-page"}`}>
                <span>{s.station_name}</span><span className="text-xs text-muted">{s.station_id}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
