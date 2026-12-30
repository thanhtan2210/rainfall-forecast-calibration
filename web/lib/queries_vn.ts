import "server-only";
import { query } from "./db";

/** Truy vấn Việt Nam — chỉ đọc schema serving_vn (rf_reader). Ngày mưa D = 19:00 hôm trước → 19:00 ngày D giờ Việt Nam. */

export type VnStation = { wmo: string; name: string; lat: number; lon: number; region: "bac" | "trung" | "nam" };
export type VnFc = VnStation & {
  issue_date: string; target_day: string; lead_d: number; threshold_mm: number; model_version: string;
  p: number; decision: "rain" | "dry" | "uncertain"; fcst_mean_mm: number | null;
};
export type VnSkill = {
  lead_d: number; threshold_mm: number; n: number; acc: number; base: number; raw_acc: number | null;
  decided_acc: number | null; coverage: number; first_day: string; last_day: string;
};

/** Bản tin mới nhất của model đang dùng (bản tin có model_version mới nhất trong ngày phát hành mới nhất). */
export const vnLatest = () =>
  query<{ issue_date: string; model_version: string }>(`
    SELECT issue_date::text, model_version FROM serving_vn.forecast
    ORDER BY issue_date DESC, created_at DESC LIMIT 1`).then((r) => r[0] ?? null);

export const vnForecast = (issue: string, version: string) =>
  query<VnFc>(`
    SELECT s.wmo, s.name, s.lat, s.lon, s.region, f.issue_date::text, f.target_day::text, f.lead_d, f.threshold_mm,
           f.model_version, f.p, f.decision, f.fcst_mean_mm
    FROM serving_vn.forecast f JOIN serving_vn.station s USING (wmo)
    WHERE f.issue_date = $1 AND f.model_version = $2
    ORDER BY f.lead_d, f.threshold_mm, array_position(ARRAY['bac', 'trung', 'nam'], s.region), s.name`, [issue, version]);

/** Độ chính xác trên các ngày đã có số đo trong `days` ngày gần nhất: mọi ngày, ngày có kết luận kèm độ phủ,
 *  so với luôn đoán lớp đông (base) và mưa dự báo thô. */
export const vnSkill = (days = 90) =>
  query<VnSkill>(`
    SELECT lead_d, threshold_mm, count(*)::int AS n, avg(correct::int)::float AS acc,
           greatest(avg(observed::int), 1 - avg(observed::int))::float AS base,
           avg(raw_correct::int)::float AS raw_acc,
           avg(correct::int) FILTER (WHERE decided)::float AS decided_acc,
           avg(decided::int)::float AS coverage, min(target_day)::text AS first_day, max(target_day)::text AS last_day
    FROM serving_vn.score
    WHERE target_day > (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date - $1::int
    GROUP BY lead_d, threshold_mm ORDER BY threshold_mm, lead_d`, [days]);

export const vnStationCount = () =>
  query<{ n: number }>("SELECT count(*)::int AS n FROM serving_vn.station").then((r) => r[0]?.n ?? 0);

// ---------- Trang trạm ----------

export const vnStation = (wmo: string) =>
  query<VnStation & { elev_m: number | null }>(
    "SELECT wmo, name, lat, lon, elev_m, region FROM serving_vn.station WHERE wmo = $1", [wmo]).then((r) => r[0] ?? null);

/** Mưa ngày đo tại trạm (ngày mưa 19:00 → 19:00), `days` ngày gần nhất. */
export const vnStationObs = (wmo: string, days = 90) =>
  query<{ day: string; rain_mm: number }>(`
    SELECT day::text, rain_mm FROM serving_vn.obs_daily
    WHERE wmo = $1 AND day > (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date - $2::int ORDER BY day`, [wmo, days]);

/** Dự báo của trạm theo các bản tin gần nhất (mọi hạn, mọi ngưỡng), kèm kết quả đo nếu đã chấm. */
export type VnStationFc = {
  issue_date: string; target_day: string; lead_d: number; threshold_mm: number; p: number;
  decision: VnFc["decision"]; fcst_mean_mm: number | null; rain_mm: number | null; correct: boolean | null;
};
export const vnStationForecasts = (wmo: string, days = 30) =>
  query<VnStationFc>(`
    SELECT f.issue_date::text, f.target_day::text, f.lead_d, f.threshold_mm, f.p, f.decision, f.fcst_mean_mm,
           s.rain_mm, s.correct
    FROM serving_vn.forecast f
    LEFT JOIN serving_vn.score s USING (issue_date, wmo, target_day, threshold_mm, model_version)
    WHERE f.wmo = $1 AND f.target_day > (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date - $2::int
    ORDER BY f.target_day DESC, f.lead_d, f.threshold_mm`, [wmo, days]);

/** Độ chính xác riêng của trạm trên mọi ngày đã chấm. */
export const vnStationSkill = (wmo: string) =>
  query<VnSkill>(`
    SELECT lead_d, threshold_mm, count(*)::int AS n, avg(correct::int)::float AS acc,
           greatest(avg(observed::int), 1 - avg(observed::int))::float AS base,
           avg(raw_correct::int)::float AS raw_acc,
           avg(correct::int) FILTER (WHERE decided)::float AS decided_acc,
           avg(decided::int)::float AS coverage, min(target_day)::text AS first_day, max(target_day)::text AS last_day
    FROM serving_vn.score WHERE wmo = $1
    GROUP BY lead_d, threshold_mm ORDER BY threshold_mm, lead_d`, [wmo]);

// ---------- Cảnh báo ----------

/** Mưa đo được ≥ `mm` trong `days` ngày gần nhất (mưa to theo quy ước KTTV: ≥ 50 mm/24 giờ). */
export const vnObservedHeavy = (mm = 50, days = 30) =>
  query<VnStation & { day: string; rain_mm: number }>(`
    SELECT s.wmo, s.name, s.lat, s.lon, s.region, o.day::text, o.rain_mm
    FROM serving_vn.obs_daily o JOIN serving_vn.station s USING (wmo)
    WHERE o.rain_mm >= $1 AND o.day > (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date - $2::int
    ORDER BY o.day DESC, o.rain_mm DESC`, [mm, days]);

/** Cảnh báo dự báo đã phát trong `days` ngày gần nhất (≥ 10 mm, kết luận "mưa") và kết quả đo. */
export const vnAlertHistory = (days = 30) =>
  query<VnStation & { issue_date: string; target_day: string; lead_d: number; p: number; rain_mm: number | null }>(`
    SELECT st.wmo, st.name, st.lat, st.lon, st.region, f.issue_date::text, f.target_day::text, f.lead_d, f.p, s.rain_mm
    FROM serving_vn.forecast f JOIN serving_vn.station st USING (wmo)
    LEFT JOIN serving_vn.score s USING (issue_date, wmo, target_day, threshold_mm, model_version)
    WHERE f.threshold_mm = 10 AND f.decision = 'rain'
      AND f.target_day > (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date - $1::int
    ORDER BY f.target_day DESC, f.lead_d, f.p DESC`, [days]);

// ---------- Chấm điểm ----------

export type VnScore = { n?: number; acc: number; ci?: [number, number]; concl_acc: number; coverage: number;
  recall: number; rain_call_right?: number; dry_call_right?: number };
export type VnHoldoutCell = { base: number; raw: number; lr: number; gb: number; blend: VnScore;
  region?: Record<string, VnScore>; month?: Record<string, VnScore> };
export type VnModel = {
  version: string;
  meta: { train_end: string; holdout_start: string; target: number; rows: number;
    cv: Record<string, { acc: number; base: number; concl_acc: number; coverage: number }>;
    conclusion_cut: Record<string, Record<string, number>> };
  holdout: { version: string; rows: number; results: Record<string, VnHoldoutCell> } | null;
};
export const vnModel = () =>
  query<VnModel>(`
    SELECT m.version, m.meta, m.holdout FROM serving_vn.model m
    ORDER BY (m.version = (SELECT model_version FROM serving_vn.forecast ORDER BY issue_date DESC, created_at DESC LIMIT 1)) DESC,
             m.updated_at DESC LIMIT 1`).then((r) => r[0] ?? null);

// ---------- Mưa gần đây, tổng quan ----------

/** Các ngày mưa gần nhất có số đo, kèm số trạm báo, trung bình và lớn nhất. */
export const vnRecentDays = (days = 30) =>
  query<{ day: string; n: number; mean_mm: number; max_mm: number; wet: number }>(`
    SELECT day::text, count(*)::int AS n, avg(rain_mm)::float AS mean_mm, max(rain_mm)::float AS max_mm,
           count(*) FILTER (WHERE rain_mm >= 1)::int AS wet
    FROM serving_vn.obs_daily
    WHERE day > (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date - $1::int
    GROUP BY day ORDER BY day DESC`, [days]);

/** Mưa đo được của mọi trạm trong một ngày mưa. */
export const vnDayObs = (day: string) =>
  query<VnStation & { rain_mm: number }>(`
    SELECT s.wmo, s.name, s.lat, s.lon, s.region, o.rain_mm
    FROM serving_vn.obs_daily o JOIN serving_vn.station s USING (wmo)
    WHERE o.day = $1 ORDER BY o.rain_mm DESC, s.name`, [day]);

/** Tổng mưa 7 ngày gần nhất của từng trạm (chỉ ngày có báo) và số ngày có báo. */
export const vnWeekTotals = (days = 7) =>
  query<VnStation & { total_mm: number; n: number }>(`
    SELECT s.wmo, s.name, s.lat, s.lon, s.region, coalesce(sum(o.rain_mm), 0)::float AS total_mm, count(o.day)::int AS n
    FROM serving_vn.station s
    LEFT JOIN serving_vn.obs_daily o ON o.wmo = s.wmo
      AND o.day > (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date - $1::int
    GROUP BY s.wmo ORDER BY total_mm DESC`, [days]);

// ---------- Lịch sử, khí hậu ----------

export type VnScope = "all" | "bac" | "trung" | "nam" | string;   // cả nước | miền | mã trạm WMO
const scopeSql = (scope: VnScope) =>
  scope === "all" ? { where: "TRUE", args: [] as string[] }
  : ["bac", "trung", "nam"].includes(scope) ? { where: "s.region = $1", args: [scope] }
  : { where: "s.wmo = $1", args: [scope] };

/** Mưa theo tháng. Trạm Việt Nam trên Ogimet thường chỉ có 15–25 ngày báo/tháng, nên tổng tháng của một trạm được
 *  quy đổi = mưa trung bình mỗi ngày đã báo × số ngày của tháng (chỉ trạm có ≥ 10 ngày báo), rồi lấy trung bình các trạm.
 *  Số ngày mưa ≥ 1 mm quy đổi cùng cách. */
export const vnMonthly = (scope: VnScope) => {
  const { where, args } = scopeSql(scope);
  return query<{ year: number; month: number; rain_mm: number; wet_days: number; n_st: number }>(`
    WITH m AS (
      SELECT o.wmo, extract(year FROM o.day)::int AS year, extract(month FROM o.day)::int AS month,
             avg(o.rain_mm) * extract(day FROM date_trunc('month', min(o.day)) + interval '1 month - 1 day') AS mm,
             avg((o.rain_mm >= 1)::int) * extract(day FROM date_trunc('month', min(o.day)) + interval '1 month - 1 day') AS wet,
             count(*) AS n
      FROM serving_vn.obs_daily o JOIN serving_vn.station s USING (wmo)
      WHERE ${where} GROUP BY 1, 2, 3)
    SELECT year, month, avg(mm)::float AS rain_mm, avg(wet)::float AS wet_days, count(*)::int AS n_st
    FROM m WHERE n >= 10 GROUP BY year, month ORDER BY year, month`, args);
};

export const vnYears = () =>
  query<{ year: number }>(`SELECT DISTINCT extract(year FROM day)::int AS year FROM serving_vn.obs_daily ORDER BY 1 DESC`);

/** Tổng mưa năm của từng trạm, quy đổi như vnMonthly: mưa trung bình mỗi ngày đã báo × số ngày của năm tính đến hôm nay
 *  (trạm thường thiếu ngày báo). Kèm số ngày báo và tổng thô của các ngày có báo. */
export const vnStationYear = (year: number) =>
  query<VnStation & { total_mm: number; raw_mm: number; n: number; max_mm: number }>(`
    SELECT s.wmo, s.name, s.lat, s.lon, s.region,
           (avg(o.rain_mm) * (least(make_date($1::int, 12, 31), (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date)
                              - make_date($1::int, 1, 1) + 1))::float AS total_mm,
           sum(o.rain_mm)::float AS raw_mm, count(*)::int AS n,
           max(o.rain_mm)::float AS max_mm
    FROM serving_vn.obs_daily o JOIN serving_vn.station s USING (wmo)
    WHERE extract(year FROM o.day) = $1 GROUP BY s.wmo ORDER BY total_mm DESC`, [year]);

/** Những ngày mưa lớn nhất (theo trạm) của một năm. */
export const vnWettest = (year: number, limit = 15) =>
  query<VnStation & { day: string; rain_mm: number }>(`
    SELECT s.wmo, s.name, s.lat, s.lon, s.region, o.day::text, o.rain_mm
    FROM serving_vn.obs_daily o JOIN serving_vn.station s USING (wmo)
    WHERE extract(year FROM o.day) = $1 ORDER BY o.rain_mm DESC LIMIT $2`, [year, limit]);

/** Mưa trung bình các trạm theo ngày (cho lịch nhiệt), theo phạm vi. */
export const vnDailyMean = (scope: VnScope) => {
  const { where, args } = scopeSql(scope);
  return query<{ day: string; mm: number }>(`
    SELECT o.day::text, avg(o.rain_mm)::float AS mm
    FROM serving_vn.obs_daily o JOIN serving_vn.station s USING (wmo)
    WHERE ${where} GROUP BY o.day ORDER BY o.day`, args);
};

/** Khí hậu tháng của một trạm (cùng dạng ClimMonth của Singapore): tháng có ≥ 10 ngày báo, quy đổi ra cả tháng như
 *  vnMonthly; bỏ tháng đang diễn ra. Kỷ lục = ngày lớn nhất thật sự đo được. */
export const vnStationClimate = (wmo: string) =>
  query<{ month: number; avg_mm: number; wet: number; heavy: number; n_years: number; y0: number; y1: number;
    rec_mm: number | null; rec_day: string | null }>(`
    WITH m AS (
      SELECT extract(year FROM day)::int AS year, extract(month FROM day)::int AS month,
             avg(rain_mm) * extract(day FROM date_trunc('month', min(day)) + interval '1 month - 1 day') AS mm,
             avg((rain_mm >= 1)::int) * extract(day FROM date_trunc('month', min(day)) + interval '1 month - 1 day') AS wet,
             avg((rain_mm >= 25)::int) * extract(day FROM date_trunc('month', min(day)) + interval '1 month - 1 day') AS heavy,
             count(*) AS n,
             max(rain_mm) AS max_mm, (array_agg(day ORDER BY rain_mm DESC))[1] AS max_day
      FROM serving_vn.obs_daily WHERE wmo = $1
        AND date_trunc('month', day) < date_trunc('month', (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date)
      GROUP BY 1, 2)
    SELECT month, avg(mm)::float AS avg_mm, avg(wet)::float AS wet, avg(heavy)::float AS heavy, count(*)::int AS n_years,
           min(year) AS y0, max(year) AS y1,
           (array_agg(max_mm ORDER BY max_mm DESC))[1]::float AS rec_mm, (array_agg(max_day ORDER BY max_mm DESC))[1]::text AS rec_day
    FROM m WHERE n >= 10 GROUP BY month ORDER BY month`, [wmo]);

/** Tháng này đến nay của trạm (so với trung bình tháng). */
export const vnStationMonthToDate = (wmo: string) =>
  query<{ mm: number | null; n: number }>(`
    SELECT sum(rain_mm)::float AS mm, count(*)::int AS n FROM serving_vn.obs_daily
    WHERE wmo = $1 AND day >= date_trunc('month', (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date)`, [wmo])
    .then((r) => r[0] ?? { mm: null, n: 0 });

// ---------- CSV ----------

export const vnCsvForecast = () =>
  query<Record<string, unknown>>(`
    SELECT f.issue_date::text, f.target_day::text, f.lead_d, f.threshold_mm, s.wmo, s.name, s.region, s.lat, s.lon,
           round(f.p::numeric, 4) AS p, f.decision, round(f.fcst_mean_mm::numeric, 2) AS raw_mm, f.model_version
    FROM serving_vn.forecast f JOIN serving_vn.station s USING (wmo)
    WHERE (f.issue_date, f.model_version) = (SELECT issue_date, model_version FROM serving_vn.forecast
                                             ORDER BY issue_date DESC, created_at DESC LIMIT 1)
    ORDER BY f.lead_d, f.threshold_mm, s.wmo`);

export const vnCsvDaily = (wmo: string) =>
  query<Record<string, unknown>>(`
    SELECT o.day::text AS rain_day, o.wmo, s.name, o.rain_mm FROM serving_vn.obs_daily o JOIN serving_vn.station s USING (wmo)
    WHERE o.wmo = $1 ORDER BY o.day`, [wmo]);
