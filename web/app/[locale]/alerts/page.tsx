import { getTranslations, setRequestLocale } from "next-intl/server";
import RainMap, { type MapPoint } from "@/components/RainMap";
import { Link } from "@/i18n/navigation";
import { fmtNum, fmtTime } from "@/lib/format";
import { alertsRecent } from "@/lib/queries";

export const revalidate = 60;

export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  return { title: (await getTranslations({ locale, namespace: "alerts" }))("title") };
}

const COLOR = { heavy: "var(--status-serious)", very_heavy: "var(--status-critical)" } as const;

export default async function AlertsPage({ params }: { params: Promise<{ locale: string }> }) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("alerts");
  const tc = await getTranslations("common");
  const rows = await alertsRecent();
  // bản đồ: mỗi trạm một chấm, giá trị = lượng mưa lớn nhất trong các cảnh báo 7 ngày, vòng = mức cao nhất
  const by = new Map<string, MapPoint>();
  for (const a of rows) {
    const p = by.get(a.station_id);
    const lv = a.level === "very_heavy" || p?.ring === "very_heavy" ? "very_heavy" : "heavy";
    by.set(a.station_id, { id: a.station_id, name: a.station_name, lat: a.lat, lon: a.lon,
      v: Math.max(a.rain_mm, p?.v ?? 0), ring: lv, label: `${tc(lv)} · ${fmtNum(Math.max(a.rain_mm, p?.v ?? 0), locale)} mm` });
  }
  const fmt = (d: string) => fmtTime(d, locale, { day: "numeric", month: "numeric", hour: "2-digit", minute: "2-digit" });
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-semibold">{t("title")}</h1>
        <p className="text-ink-2">{t("subtitle")}</p>
      </div>
      <div className="card p-3 text-sm">
        <b>{t("rules")}:</b> <span style={{ color: "var(--ink-2)" }}>● {t("ruleHeavy")} · ● {t("ruleVeryHeavy")}</span>
      </div>
      <RainMap points={[...by.values()]} breaks={[30, 40, 50, 70, 90, 120]} height={400} />
      <h2 className="font-medium">{t("recent")}</h2>
      {rows.length === 0 ? <p className="text-ink-2">{tc("noData")}</p> : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-ink-2">
              <tr><th className="py-1">{t("time")}</th><th>{t("level")}</th><th>{tc("station")}</th><th className="text-right">{t("amount")}</th></tr>
            </thead>
            <tbody>
              {rows.map((a) => (
                <tr key={`${a.station_id}-${a.level}-${a.episode_start}`} className="border-t border-line">
                  <td className="py-1 whitespace-nowrap">{fmt(a.event_time)}</td>
                  <td className="whitespace-nowrap">
                    <span className="mr-1 inline-block h-2.5 w-2.5 rounded-full" style={{ background: COLOR[a.level] }} />
                    {tc(a.level)}{a.active && <b> · {tc("active")}</b>}
                    {a.status === "late" && <span className="text-muted"> · {t("late")}</span>}
                  </td>
                  <td><Link href={`/station/${a.station_id}`} className="hover:underline">{a.station_name}</Link></td>
                  <td className="text-right whitespace-nowrap">{fmtNum(a.rain_mm, locale)} mm / {a.window_min}′</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
