"use client";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { useRouter } from "@/i18n/navigation";

/** Ô tìm trạm theo tên hoặc mã (datalist); chọn xong → trang chi tiết trạm. */
export default function StationSearch({ stations }: { stations: { station_id: string; station_name: string }[] }) {
  const t = useTranslations("common");
  const router = useRouter();
  const [v, setV] = useState("");
  const go = (text: string) => {
    const s = stations.find((x) => `${x.station_name} (${x.station_id})` === text || x.station_id === text.toUpperCase());
    if (s) router.push(`/station/${s.station_id}`);
  };
  return (
    <div>
      <input list="rf-stations" value={v} placeholder={t("searchStation")} aria-label={t("searchStation")}
        onChange={(e) => { setV(e.target.value); go(e.target.value); }}
        onKeyDown={(e) => e.key === "Enter" && go(v)}
        className="w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm outline-none focus:border-accent" />
      <datalist id="rf-stations">
        {stations.map((s) => <option key={s.station_id} value={`${s.station_name} (${s.station_id})`} />)}
      </datalist>
    </div>
  );
}
