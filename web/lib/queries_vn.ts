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
