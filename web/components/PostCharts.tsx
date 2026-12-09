import { getTranslations } from "next-intl/server";
import Bars from "@/components/Bars";
import PostMap from "@/components/PostMap";
import { fmtNum } from "@/lib/format";

type Daily = { day: string; mm: number }[];
type Data = {
  daily?: Daily; hourly?: { h: string; mm: number }[]; years?: { year: number; mm: number }[];
  stations?: { id: string; name: string; mm: number; lat: number; lon: number }[]; avg?: number | null;
  outlook?: { day: string; p1: number; p10: number | null; clim: number | null; mm: number; low: boolean }[];
};
const sec = (s: string) => Math.floor(new Date(s.length === 10 ? `${s}T00:00:00Z` : s).getTime() / 1000);

/** Cùng tháng qua các năm (cột), năm của bài tô đậm, vạch trung bình. SVG phía server. */
function YearBars({ years, highlight, avg, locale }: { years: { year: number; mm: number }[]; highlight: number; avg?: number | null; locale: string }) {
  const W = 720, H = 200, L = 40, B = 22, max = Math.max(1, ...years.map((y) => y.mm)) * 1.1;
  const bw = (W - L) / years.length;
  const y = (v: number) => 8 + (H - 8 - B) * (1 - v / max);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="years">
      {[0, max / 2, max].map((v) => (
        <g key={v}>
          <line x1={L} x2={W} y1={y(v)} y2={y(v)} stroke={v === 0 ? "var(--axis)" : "var(--grid)"} />
          <text x={L - 6} y={y(v) + 4} fontSize={10} textAnchor="end" fill="var(--muted)">{fmtNum(v, locale, 0)}</text>
        </g>
      ))}
      {years.map((d, i) => (
        <g key={d.year}>
          <rect x={L + i * bw + bw * 0.15} y={y(d.mm)} width={bw * 0.7} height={y(0) - y(d.mm)} rx={3}
            fill={d.year === highlight ? "var(--series-1)" : "color-mix(in srgb, var(--series-1) 35%, transparent)"}>
            <title>{`${d.year}: ${fmtNum(d.mm, locale, 0)} mm`}</title>
          </rect>
          <text x={L + i * bw + bw / 2} y={H - 6} fontSize={10} textAnchor="middle" fill={d.year === highlight ? "var(--ink)" : "var(--muted)"}
            fontWeight={d.year === highlight ? 600 : 400}>{String(d.year).slice(2)}</text>
        </g>
      ))}
      {avg != null && <line x1={L} x2={W} y1={y(avg)} y2={y(avg)} stroke="var(--ink)" strokeDasharray="4 3" />}
    </svg>
  );
}

/** Nhận định: khả năng mưa 7 ngày (cột; mờ khi độ tin cậy thấp), vạch đứt là mức thường gặp. SVG phía server. */
function OutlookBars({ days, locale }: { days: NonNullable<Data["outlook"]>; locale: string }) {
  const W = 720, H = 210, L = 40, B = 24;
  const bw = (W - L) / days.length;
  const y = (v: number) => 8 + (H - 8 - B) * (1 - v);
  const dayLabel = (d: string) => new Intl.DateTimeFormat(locale, { weekday: "short", day: "numeric", timeZone: "UTC" }).format(new Date(d + "T00:00:00Z"));
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="outlook">
      {[0, 0.5, 1].map((v) => (
        <g key={v}>
          <line x1={L} x2={W} y1={y(v)} y2={y(v)} stroke={v === 0 ? "var(--axis)" : "var(--grid)"} />
          <text x={L - 6} y={y(v) + 4} fontSize={10} textAnchor="end" fill="var(--muted)">{Math.round(v * 100)}%</text>
        </g>
      ))}
      {days.map((d, i) => {
        const x = L + i * bw;
        return (
          <g key={d.day} opacity={d.low ? 0.55 : 1}>
            <rect x={x + bw * 0.2} y={y(d.p1)} width={bw * 0.6} height={y(0) - y(d.p1)} rx={3} fill="var(--series-1)">
              <title>{`${d.day}: ${Math.round(d.p1 * 100)}%`}</title>
            </rect>
            <text x={x + bw / 2} y={y(d.p1) - 4} fontSize={11} textAnchor="middle" fill="var(--ink)">{Math.round(d.p1 * 100)}%</text>
            {d.clim != null && <line x1={x + bw * 0.12} x2={x + bw * 0.88} y1={y(d.clim)} y2={y(d.clim)} stroke="var(--ink)" strokeDasharray="4 3" />}
            <text x={x + bw / 2} y={H - 7} fontSize={10} textAnchor="middle" fill="var(--muted)">{dayLabel(d.day)}</text>
          </g>
        );
      })}
    </svg>
  );
}

/** Biểu đồ đi kèm bài tự động, theo loại: tuần (cột theo ngày), tháng (cột theo ngày + cùng tháng các năm), sự kiện (cột theo giờ + bản đồ). */
export default async function PostCharts({ kind, data, locale, slug }: { kind: string; data: Data | null; locale: string; slug: string }) {
  if (!data || kind === "note") return null;
  const t = await getTranslations("blog");
  const box = "card space-y-2 p-4";
  return (
    <div className="space-y-4">
      {data.daily && data.daily.length > 0 && (
        <section className={box}>
          <h2 className="font-medium">{t("chartDaily")}</h2>
          <Bars x={data.daily.map((d) => sec(d.day))} y={data.daily.map((d) => d.mm)} shifted daily height={170} />
        </section>
      )}
      {kind === "monthly" && data.years && data.years.length > 1 && (
        <section className={box}>
          <h2 className="font-medium">{t("chartYears")}</h2>
          <YearBars years={data.years} highlight={Number(slug.slice(6, 10))} avg={data.avg} locale={locale} />
          <p className="text-xs text-muted">{t("chartYearsNote")}</p>
        </section>
      )}
      {data.hourly && data.hourly.length > 0 && (
        <section className={box}>
          <h2 className="font-medium">{t("chartHourly")}</h2>
          <Bars x={data.hourly.map((d) => sec(d.h))} y={data.hourly.map((d) => d.mm)} shifted height={170} />
        </section>
      )}
      {kind === "outlook" && data.outlook && data.outlook.length > 0 && (
        <section className={box}>
          <h2 className="font-medium">{t("chartOutlook")}</h2>
          <OutlookBars days={data.outlook} locale={locale} />
          <p className="text-xs text-muted">{t("chartOutlookNote")}</p>
        </section>
      )}
      {data.stations && data.stations.length > 0 && (
        <section className={box}>
          <h2 className="font-medium">{t("chartMap")}</h2>
          <PostMap stations={data.stations} />
        </section>
      )}
    </div>
  );
}
