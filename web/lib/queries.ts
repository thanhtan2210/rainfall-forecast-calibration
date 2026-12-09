import "server-only";
import { query } from "./db";

/** Mọi truy vấn của web — chỉ đọc view web.* và bảng serving.* (rf_reader). Ngày '*_sgt' là ngày Singapore. */

export type Station = { station_id: string; station_name: string; lat: number; lon: number };
export type Latest = Station & {
  event_time: string; rain_5min: number; rain_1h: number; rain_3h: number; rain_24h: number; rain_today: number;
  today_sgt: string; updated_at: string; stale: boolean;
};
export type Fc = Station & {
  issue_time: string; issue_date_sgt: string; target_day_sgt: string; lead_d: number; model_version: string; method: string;
  confidence: string; n_models: number; station_active: boolean; p_ge_1: number; p_ge_10: number | null; p_ge_25: number | null;
  pred_mm: number; pred_median_mm: number;
};
export type Alert = Station & {
  level: "heavy" | "very_heavy"; episode_start: string; event_time: string; window_min: number; rain_mm: number;
  threshold_mm: number; detected_time: string; status: string; active: boolean;
};

export const stations = () =>
  query<Station>("SELECT station_id, station_name, lat, lon FROM serving.dim_station ORDER BY station_name");

/** Mưa mới nhất; stale = trạm không có mốc mới trong 60 phút so với trạm mới nhất. */
export const latest = () =>
  query<Latest>(`
    WITH m AS (SELECT max(event_time) t FROM serving.obs_latest)
    SELECT s.station_id, s.station_name, s.lat, s.lon, o.event_time, o.rain_5min, o.rain_1h, o.rain_3h, o.rain_24h,
           CASE WHEN o.today_sgt = (now() AT TIME ZONE 'Asia/Singapore')::date THEN o.rain_today ELSE 0 END AS rain_today,
           o.today_sgt::text, o.updated_at, (o.event_time < m.t - interval '60 minutes') AS stale
    FROM serving.obs_latest o JOIN serving.dim_station s USING (station_id), m`);

export const forecastCurrent = () => query<Fc>("SELECT * FROM web.forecast_current ORDER BY lead_d, station_name");

export type IslandFc = { target_day_sgt: string; lead_d: number; issue_date_sgt: string; n_stations: number; p_ge_1: number;
  p_ge_10: number | null; p_ge_25: number | null; frac_likely_rain: number; pred_mm: number; low_confidence: boolean };
export const islandForecast = () =>
  query<IslandFc>("SELECT target_day_sgt::text, lead_d, issue_date_sgt::text, n_stations, p_ge_1, p_ge_10, p_ge_25, frac_likely_rain, pred_mm, low_confidence FROM web.island_forecast ORDER BY lead_d");

export type RegionFc = { target_day_sgt: string; lead_d: number; region: string; n_stations: number;
  p_ge_1: number; p_ge_10: number; p_ge_25: number; clim_ge_25: number | null };
/** Dự báo theo vùng (cal-region) của ngày phát hành mới nhất: P(≥ ngưỡng ở ít nhất một trạm của vùng). */
export const regionForecast = () =>
  query<RegionFc>(`SELECT target_day_sgt::text, lead_d, region, n_stations, p_ge_1, p_ge_10, p_ge_25, clim_ge_25
    FROM serving.forecast_region WHERE issue_date_sgt = (SELECT max(issue_date_sgt) FROM serving.forecast_region)
      AND target_day_sgt > (now() AT TIME ZONE 'Asia/Singapore')::date - 1
    ORDER BY lead_d, region`);

export const alertsRecent = () =>
  query<Alert>("SELECT station_id, station_name, lat, lon, level, episode_start, event_time, window_min, rain_mm, threshold_mm, detected_time, status, active FROM web.alert_recent ORDER BY event_time DESC");

// ---- trạm
export const station = async (id: string) =>
  (await query<Station & { cluster: number | null }>(
    "SELECT s.station_id, s.station_name, s.lat, s.lon, c.cluster FROM serving.dim_station s LEFT JOIN serving.station_cluster c USING (station_id) WHERE station_id = $1",
    [id]))[0];

/** Mưa 5 phút từ 00:00 SGT hôm nay (mốc là cuối khoảng 5 phút). */
export const station5min = (id: string) =>
  query<{ t: string; mm: number }>(`
    SELECT event_time AS t, value_mm AS mm FROM serving.obs_5min
    WHERE station_id = $1 AND event_time > date_trunc('day', now() AT TIME ZONE 'Asia/Singapore') AT TIME ZONE 'Asia/Singapore'
    ORDER BY event_time`, [id]);

/** Mưa theo giờ 48 giờ qua; hour_start_sgt là giờ SGT lưu dạng UTC. */
export const stationHourly = (id: string) =>
  query<{ h: string; mm: number }>(`
    SELECT hour_start_sgt AS h, rain_mm AS mm FROM serving.obs_hourly
    WHERE station_id = $1 AND hour_start_sgt >= (now() AT TIME ZONE 'Asia/Singapore' - interval '48 hours') AT TIME ZONE 'UTC'
    ORDER BY hour_start_sgt`, [id]);

export const stationForecast = (id: string) =>
  query<Fc>("SELECT * FROM web.forecast_current WHERE station_id = $1 ORDER BY lead_d", [id]);

export const stationDaily = (id: string) =>
  query<{ day: string; mm: number; valid: boolean }>(`
    SELECT day_sgt::text AS day, rain_mm AS mm, is_label_valid AS valid FROM serving.obs_daily
    WHERE station_id = $1 AND day_sgt > (now() AT TIME ZONE 'Asia/Singapore')::date - 31 ORDER BY day_sgt`, [id]);

/** Dự báo hạn 1 ngày của CURRENT (selection latest, như trang web hiển thị) đã chấm điểm, 30 ngày qua. */
export const stationPast = (id: string) =>
  query<{ day: string; p: number; obs: number; y: number }>(`
    SELECT sc.target_day_sgt::text AS day, sc.p_ge_1 AS p, sc.obs_mm AS obs, sc.y_ge_1 AS y FROM serving.score sc
    JOIN serving.model_registry r ON sc.source = r.model_version || '_latest' AND r.role = 'current'
    WHERE sc.station_id = $1 AND sc.lead_d = 1 AND sc.target_day_sgt > (now() AT TIME ZONE 'Asia/Singapore')::date - 31
    ORDER BY sc.target_day_sgt`, [id]);

// ---- lịch sử
export type HistMonth = { year: number; month: number; rain_mm: number; wet_days: number; n_days: number; n_st: number };
/** Theo tháng cho một trạm, một cụm hoặc toàn đảo (trung bình các trạm). */
export const historyMonthly = (scope: string) => {
  const where = scope === "island" ? "" : scope.startsWith("c:") ? "WHERE station_id IN (SELECT station_id FROM serving.station_cluster WHERE cluster = $1)" : "WHERE station_id = $1";
  const params = scope === "island" ? [] : [scope.startsWith("c:") ? Number(scope.slice(2)) : scope];
  return query<HistMonth>(`
    SELECT year, month, avg(rain_mm) AS rain_mm, avg(wet_days) AS wet_days, sum(n_days) AS n_days, count(*) AS n_st
    FROM serving.history_station_month ${where} ${where ? "AND" : "WHERE"} n_days >= 20
    GROUP BY year, month ORDER BY year, month`, params);
};
export const historyYears = () =>
  query<{ year: number }>("SELECT DISTINCT year FROM serving.history_station_month ORDER BY year DESC");

export const stationYear = (year: number) =>
  query<Station & { rain_mm: number; wet_days: number; n_days: number; cluster: number | null }>(`
    SELECT s.station_id, s.station_name, s.lat, s.lon, sum(h.rain_mm) AS rain_mm, sum(h.wet_days) AS wet_days,
           sum(h.n_days) AS n_days, c.cluster
    FROM serving.history_station_month h JOIN serving.dim_station s USING (station_id)
    LEFT JOIN serving.station_cluster c USING (station_id)
    WHERE h.year = $1 GROUP BY s.station_id, s.station_name, s.lat, s.lon, c.cluster
    HAVING sum(h.n_days) >= 300 ORDER BY rain_mm DESC`, [year]);

export const wettestDays = (year: number | null) =>
  query<{ day: string; mean_mm: number; max_mm: number; max_station: string; station_name: string; wet_frac: number }>(`
    SELECT d.day_sgt::text AS day, d.mean_mm, d.max_mm, d.max_station, s.station_name, d.wet_frac
    FROM serving.history_island_day d LEFT JOIN serving.dim_station s ON s.station_id = d.max_station
    WHERE ($1::int IS NULL OR extract(year FROM d.day_sgt) = $1) AND d.n_stations >= 20
    ORDER BY d.mean_mm DESC LIMIT 10`, [year]);

// ---- độ tin cậy
export const registry = () => query<{ model_version: string; role: string }>("SELECT model_version, role FROM serving.model_registry");
export type Rel = { source: string; lead_d: number; season: string | null; bin: number; n: number; p_mean: number; freq: number };
export const reliability = (win: string) =>
  query<Rel>("SELECT source, lead_d, season, bin, n, p_mean, freq FROM web.reliability WHERE win = $1", [win]);
export type Skill = { source: string; lead_d: number; n: number; day_min: string; day_max: string; bss_all: number | null;
  bss10_all: number | null; bss25_all: number | null; bss_30d: number | null; auc_30d: number | null; window_end: string | null };
export const skillSummary = () =>
  query<Skill>("SELECT source, lead_d, n, day_min::text, day_max::text, bss_all, bss10_all, bss25_all, bss_30d, auc_30d, window_end::text FROM web.skill_summary");

/** BSS theo (nguồn, hạn) trên CÙNG giai đoạn: từ ngày mục tiêu đầu tiên có điểm của dự báo web (CURRENT, latest) —
 *  để các nguồn so được với nhau (tham chiếu climatology như nhau, cùng mùa). */
export const skillSamePeriod = () =>
  query<{ source: string; lead_d: number; n: number; bss: number | null; day_min: string; day_max: string }>(`
    WITH cur AS (SELECT model_version || '_latest' AS src FROM serving.model_registry WHERE role = 'current'),
         p AS (SELECT min(target_day_sgt) AS d FROM serving.score WHERE source = (SELECT src FROM cur))
    SELECT source, lead_d, count(*) AS n, 1 - avg(brier) / nullif(avg(brier_clim), 0) AS bss,
           min(target_day_sgt)::text AS day_min, max(target_day_sgt)::text AS day_max
    FROM serving.score, p WHERE target_day_sgt >= p.d GROUP BY source, lead_d`);

// ---- nội bộ
export const opsCycles = () =>
  query<{ kind: string; started: string; seconds: number | null; status: string; detail: unknown }>(
    "SELECT kind, started, seconds, status, detail FROM web.ops_cycles ORDER BY started DESC");
export const opsFreshness = async () => (await query<Record<string, string | null>>("SELECT * FROM web.ops_freshness"))[0];
export const syncState = () =>
  query<{ table_name: string; delta_version: number; n_rows: number; synced_at: string }>(
    "SELECT table_name, delta_version, n_rows, synced_at FROM serving.sync_state ORDER BY table_name");
export const qcRecent = () =>
  query<{ station_id: string; station_name: string; check: string; n: number; last: string }>(`
    SELECT q.station_id, s.station_name, q."check", count(*) AS n, max(q.window_start) AS last FROM serving.qc q
    LEFT JOIN serving.dim_station s USING (station_id) WHERE q.window_start > now() - interval '7 days'
    GROUP BY 1, 2, 3 ORDER BY n DESC`);
export const skillTimeline = () =>
  query<{ window_end: string; source: string; lead_d: number; bss: number | null; bss_10: number | null; bss_25: number | null; auc: number | null; n: number }>(`
    SELECT window_end::text, source, lead_d, bss, bss_10, bss_25, auc, n FROM serving.skill_rolling
    WHERE window_end > (SELECT max(window_end) FROM serving.skill_rolling) - 60
      AND (source IN (SELECT model_version || '_parity' FROM serving.model_registry)
           OR source IN (SELECT model_version || '_latest' FROM serving.model_registry) OR source LIKE 'nea_%')
    ORDER BY window_end`);
export const labelCoverage = () =>
  query<{ station_id: string; station_name: string; n: number; valid: number; final: number }>(`
    SELECT d.station_id, s.station_name, count(*) AS n, count(*) FILTER (WHERE d.is_label_valid) AS valid,
           count(*) FILTER (WHERE d.is_final) AS final
    FROM serving.obs_daily d LEFT JOIN serving.dim_station s USING (station_id)
    WHERE d.day_sgt > (now() AT TIME ZONE 'Asia/Singapore')::date - 90 GROUP BY 1, 2
    ORDER BY count(*) FILTER (WHERE d.is_label_valid)::float / count(*)`);
export const forecastCompleteness = () =>
  query<{ lead_d: number; n: number; m: Record<string, number> }>(`
    SELECT lead_d, count(*) AS n,
           jsonb_build_object('ecmwf_ifs025', avg((fcst_ecmwf_ifs025_mm IS NOT NULL)::int), 'gfs_seamless', avg((fcst_gfs_seamless_mm IS NOT NULL)::int),
                              'gem_global', avg((fcst_gem_global_mm IS NOT NULL)::int), 'jma_seamless', avg((fcst_jma_seamless_mm IS NOT NULL)::int),
                              'ecmwf_aifs025_single', avg((fcst_ecmwf_aifs025_single_mm IS NOT NULL)::int)) AS m
    FROM serving.forecast WHERE selection = 'parity' AND issue_date_sgt > (now() AT TIME ZONE 'Asia/Singapore')::date - 30
      AND model_version IN (SELECT model_version FROM serving.model_registry WHERE role = 'current')
    GROUP BY lead_d ORDER BY lead_d`);

// ---- trang chủ: mưa theo giờ toàn đảo, câu chuyện tháng này, phát lại 5 phút
/** Mưa theo giờ 24 giờ qua, trung bình các trạm (hour_start_sgt: giờ SGT lưu dạng UTC). */
export const islandHourly24 = () =>
  query<{ h: string; mm: number; wet: number; n: number }>(`
    SELECT hour_start_sgt AS h, avg(rain_mm) AS mm, avg((rain_mm > 0)::int)::float8 AS wet, count(*) AS n
    FROM serving.obs_hourly
    WHERE hour_start_sgt >= date_trunc('hour', now() AT TIME ZONE 'Asia/Singapore' - interval '23 hours') AT TIME ZONE 'UTC'
    GROUP BY 1 HAVING count(*) >= 20 ORDER BY 1`);

/** Mưa toàn đảo (trung bình trạm) theo ngày, mọi năm — lịch nhiệt và các con số "so với mọi năm". */
export const islandDays = () =>
  query<{ day: string; mm: number; wet: number }>(
    "SELECT day_sgt::text AS day, mean_mm AS mm, wet_frac AS wet FROM serving.history_island_day WHERE n_stations >= 20 ORDER BY day_sgt");

/** Mưa 5 phút mọi trạm trong `hours` giờ qua (phát lại trên bản đồ). */
export const replay5min = (hours: number) =>
  query<{ station_id: string; t: string; mm: number }>(`
    SELECT station_id, event_time AS t, value_mm AS mm FROM serving.obs_5min
    WHERE event_time > (SELECT max(event_time) FROM serving.obs_5min) - make_interval(hours => $1::int)
      AND value_mm IS NOT NULL ORDER BY event_time`, [hours]);

/** Số liệu cho khung "Cần chú ý" (trang nội bộ): ngày phát hành gần nhất của CURRENT theo selection, trạm im lặng. */
export const adminHealth = async () =>
  (await query<{ parity_issue: string | null; latest_issue: string | null; silent: number; n_stations: number; last_sync: string | null }>(`
    WITH cur AS (SELECT model_version FROM serving.model_registry WHERE role = 'current' LIMIT 1)
    SELECT (SELECT max(issue_date_sgt)::text FROM serving.forecast f, cur WHERE f.model_version = cur.model_version AND selection = 'parity') AS parity_issue,
           (SELECT max(issue_date_sgt)::text FROM serving.forecast f, cur WHERE f.model_version = cur.model_version AND selection = 'latest') AS latest_issue,
           (SELECT count(*) FROM serving.obs_latest WHERE event_time < (SELECT max(event_time) FROM serving.obs_latest) - interval '60 minutes')::int AS silent,
           (SELECT count(*) FROM serving.obs_latest)::int AS n_stations,
           (SELECT max(synced_at) FROM serving.sync_state) AS last_sync`))[0];

// ---- khí hậu tại trạm (trang trạm, tab Khí hậu)
export type ClimMonth = { month: number; avg_mm: number; wet: number; heavy: number; n_years: number; y0: number; y1: number;
  rec_mm: number | null; rec_day: string | null };
/** Trung bình theo tháng các năm có ≥ 20 ngày số liệu; bỏ tháng hiện tại (chưa trọn). Kỷ lục = ngày mưa lớn nhất trong mọi năm. */
export const stationClimate = (id: string) =>
  query<ClimMonth>(`
    SELECT month, avg(rain_mm) AS avg_mm, avg(wet_days)::float8 AS wet, avg(days_ge_25)::float8 AS heavy, count(*)::int AS n_years,
           min(year) AS y0, max(year) AS y1,
           (array_agg(max_day_mm ORDER BY max_day_mm DESC NULLS LAST))[1] AS rec_mm,
           (array_agg(max_day ORDER BY max_day_mm DESC NULLS LAST))[1]::text AS rec_day
    FROM serving.history_station_month
    WHERE station_id = $1 AND n_days >= 20
      AND (year, month) <> (extract(year FROM now() AT TIME ZONE 'Asia/Singapore')::int, extract(month FROM now() AT TIME ZONE 'Asia/Singapore')::int)
    GROUP BY month ORDER BY month`, [id]);

/** Mưa từ đầu tháng (giờ SGT) tới hôm qua tại trạm, chỉ ngày có nhãn hợp lệ. */
export const stationMonthToDate = async (id: string) =>
  (await query<{ mm: number | null; n: number }>(`
    SELECT sum(rain_mm) AS mm, count(*)::int AS n FROM serving.obs_daily
    WHERE station_id = $1 AND is_label_valid
      AND day_sgt >= date_trunc('month', now() AT TIME ZONE 'Asia/Singapore')::date
      AND day_sgt < (now() AT TIME ZONE 'Asia/Singapore')::date`, [id]))[0];

// ---- "trạm của tôi" (trang chủ) và tải CSV
export type MyStation = Station & { rain_today: number | null; rain_1h: number | null; event_time: string | null; stale: boolean;
  fc: { day: string; p1: number; p10: number | null; p25: number | null }[] };
/** Mưa mới nhất + 3 ngày dự báo đầu cho các trạm được ghim (tối đa 3 mã, đã kiểm định dạng ở route). */
export const myStations = (ids: string[]) =>
  query<MyStation>(`
    WITH m AS (SELECT max(event_time) t FROM serving.obs_latest)
    SELECT s.station_id, s.station_name, s.lat, s.lon,
           CASE WHEN o.today_sgt = (now() AT TIME ZONE 'Asia/Singapore')::date THEN o.rain_today ELSE 0 END AS rain_today,
           o.rain_1h, o.event_time, coalesce(o.event_time < m.t - interval '60 minutes', true) AS stale,
           coalesce((SELECT jsonb_agg(jsonb_build_object('day', f.target_day_sgt, 'p1', f.p_ge_1, 'p10', f.p_ge_10, 'p25', f.p_ge_25) ORDER BY f.lead_d)
                     FROM web.forecast_current f WHERE f.station_id = s.station_id AND f.target_day_sgt >= (now() AT TIME ZONE 'Asia/Singapore')::date
                       AND f.lead_d <= 4), '[]') AS fc
    FROM serving.dim_station s LEFT JOIN serving.obs_latest o USING (station_id), m
    WHERE s.station_id = ANY($1)`, [ids]);

export const csvForecast = () =>
  query<Record<string, unknown>>(`
    SELECT station_id, station_name, issue_date_sgt::text, target_day_sgt::text, lead_d, round(p_ge_1::numeric, 4) AS p_ge_1,
           round(p_ge_10::numeric, 4) AS p_ge_10, round(p_ge_25::numeric, 4) AS p_ge_25, round(pred_mm::numeric, 2) AS pred_mm,
           round(p_clim::numeric, 4) AS p_clim, confidence, model_version
    FROM web.forecast_current ORDER BY station_id, lead_d`);
export const csvDaily = (id: string) =>
  query<Record<string, unknown>>(`
    SELECT station_id, day_sgt::text, round(rain_mm::numeric, 2) AS rain_mm, n_readings, is_label_valid, is_final
    FROM serving.obs_daily WHERE station_id = $1 ORDER BY day_sgt`, [id]);
export const csv5min = (id: string) =>
  query<Record<string, unknown>>(`
    SELECT station_id, to_char(event_time AT TIME ZONE 'Asia/Singapore', 'YYYY-MM-DD"T"HH24:MI') AS event_time_sgt, value_mm
    FROM serving.obs_5min WHERE station_id = $1 ORDER BY event_time`, [id]);

/** Sức khỏe bản chính 30 ngày (web.model_health): ECE theo ngưỡng, số ngày BSS âm liền. */
export const modelHealth = () =>
  query<{ source: string; threshold_mm: number; ece_30d: number; n_30d: number; neg_days: number; status: "ok" | "warn" }>(
    "SELECT source, threshold_mm, ece_30d, n_30d, neg_days, status FROM web.model_health ORDER BY source, threshold_mm");
