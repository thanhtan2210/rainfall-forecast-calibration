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
    ORDER BY f.lead_d, f.threshold_mm, s.region, s.name`, [issue, version]);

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
