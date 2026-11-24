"use client";
import { useLocale, useTranslations } from "next-intl";
import Legend from "@/components/Legend";
import RainMap from "@/components/RainMap";
import { fmtNum } from "@/lib/format";

const BREAKS = [5, 10, 20, 40, 60, 90]; // mm / ngày

/** Bản đồ lượng mưa cả ngày theo trạm cho bài sự kiện mưa lớn. */
export default function PostMap({ stations }: { stations: { id: string; name: string; mm: number; lat: number; lon: number }[] }) {
  const locale = useLocale();
  const t = useTranslations("blog");
  return (
    <div className="space-y-2">
      <RainMap height={380} breaks={BREAKS}
        points={stations.map((s) => ({ id: s.id, name: s.name, lat: s.lat, lon: s.lon, v: s.mm, label: `${fmtNum(s.mm, locale)} mm` }))} />
      <Legend breaks={BREAKS} fmt={(x) => fmtNum(x, locale, 0)} title={`${t("dayTotal")} (mm)`} />
    </div>
  );
}
