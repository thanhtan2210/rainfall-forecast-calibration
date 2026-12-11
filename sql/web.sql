-- View cho web (schema `web`), chạy bởi rf_writer sau sql/serving.sql trong mỗi lần đồng bộ; chạy lại nhiều lần an toàn.
-- Web chỉ đọc các view này và bảng serving.* bằng rf_reader. Giờ: mọi cột *_sgt là giờ/ngày Singapore; riêng
-- serving.obs_hourly.hour_start_sgt là giờ SGT lưu dạng timestamptz "UTC" (đọc theo UTC sẽ ra đúng giờ SGT).
CREATE SCHEMA IF NOT EXISTS web;
GRANT USAGE ON SCHEMA web TO rf_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA web GRANT SELECT ON TABLES TO rf_reader;
-- view thường: xóa rồi tạo lại mỗi lần (CREATE OR REPLACE không đổi được kiểu cột); materialized view giữ nguyên —
-- đổi định nghĩa của chúng thì DROP MATERIALIZED VIEW thủ công trước
DROP VIEW IF EXISTS web.model_health, web.island_forecast, web.forecast_current, web.alert_recent, web.station_month_clim, web.ops_cycles,
    web.ops_freshness CASCADE;

-- Bản mô hình: CURRENT / SHADOW (rainfall.serving.sync_postgres ghi lại từ models/cal-v1-pooled mỗi lần đồng bộ)
CREATE TABLE IF NOT EXISTS serving.model_registry (
    model_version text PRIMARY KEY,
    role          text NOT NULL,                -- 'current' | 'shadow'
    synced_at     timestamptz NOT NULL DEFAULT now()
);

-- Lần phát hành mới nhất của CURRENT, mỗi (trạm, hạn) một dòng; hàng không có mô hình nào thì lấy dòng raw-clim-shrink-v1
-- của cùng lần phát hành. Dùng selection = 'latest' (lần chạy mô hình mới nhất): 'parity' chỉ có số liệu khi backfill
-- Open-Meteo Previous Runs (bản ghi Single Runs live không vào parity), nên trễ vài ngày; trên cùng khóa 10–11/2026
-- latest có BSS bằng hoặc cao hơn parity ở 4/6 hạn (docs/operations/changelog.md mục 15). Ngày phát hành mới nhất lấy trên CẢ HAI
-- (ưu tiên latest khi cùng ngày): khi latest bị trễ (11/2026: latest dừng ở 27/11 trong khi parity đã có 29/11) web vẫn mới.
CREATE OR REPLACE VIEW web.forecast_current AS
WITH cur AS (SELECT model_version FROM serving.model_registry WHERE role = 'current' LIMIT 1),
     iss AS (SELECT max(f.issue_date_sgt) AS d FROM serving.forecast f, cur
             WHERE f.model_version = cur.model_version AND f.selection IN ('latest', 'parity'))
SELECT DISTINCT ON (f.station_id, f.lead_d)
       f.station_id, s.station_name, s.lat, s.lon, f.issue_time, f.issue_date_sgt, f.target_day_sgt, f.lead_d,
       f.model_version, f.method, f.confidence, f.n_models, f.station_active,
       f.p_ge_1, f.p_ge_10, f.p_ge_25, f.pred_mm, f.pred_median_mm, f.p_clim
FROM serving.forecast f
JOIN iss ON f.issue_date_sgt = iss.d
JOIN serving.dim_station s USING (station_id)
CROSS JOIN cur
WHERE f.selection IN ('latest', 'parity') AND f.model_version IN (cur.model_version, 'raw-clim-shrink-v1')
ORDER BY f.station_id, f.lead_d, (f.model_version = cur.model_version) DESC, (f.selection = 'latest') DESC;

-- Tóm tắt toàn đảo theo ngày mục tiêu (chỉ trạm đang hoạt động)
CREATE OR REPLACE VIEW web.island_forecast AS
SELECT issue_date_sgt, target_day_sgt, lead_d, count(*) AS n_stations,
       avg(p_ge_1) AS p_ge_1, avg(p_ge_10) AS p_ge_10, avg(p_ge_25) AS p_ge_25,
       avg((p_ge_1 >= 0.5)::int)::float8 AS frac_likely_rain, avg(pred_mm) AS pred_mm, max(p_ge_1) AS p_ge_1_max,
       bool_or(confidence = 'low') AS low_confidence
FROM web.forecast_current WHERE station_active
GROUP BY issue_date_sgt, target_day_sgt, lead_d;

-- Cảnh báo mưa lớn
CREATE OR REPLACE VIEW web.alert_recent AS
SELECT a.*, s.station_name, s.lat, s.lon, (a.event_time > now() - interval '3 hours') AS active
FROM serving.alert a JOIN serving.dim_station s USING (station_id)
WHERE a.event_time > now() - interval '7 days';

-- Mùa (như rainfall.model.baseline.SEASONS)
CREATE OR REPLACE FUNCTION web.season(m int) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE WHEN m IN (12, 1, 2, 3) THEN 'ne' WHEN m IN (4, 5) THEN 'inter1' WHEN m IN (6, 7, 8, 9) THEN 'sw' ELSE 'inter2' END $$;

-- Reliability (P dự báo theo 10 khoảng → tần suất thực) theo nguồn, hạn, mùa; cửa sổ 90 ngày gần nhất và toàn bộ.
-- Materialized (serving.score lớn); làm mới cuối mỗi lần đồng bộ.
CREATE MATERIALIZED VIEW IF NOT EXISTS web.reliability AS
WITH s AS (SELECT source, lead_d, web.season(extract(month FROM target_day_sgt)::int) AS season, target_day_sgt,
                  least(floor(p_ge_1 * 10), 9)::int AS bin, p_ge_1, y_ge_1
           FROM serving.score WHERE p_ge_1 IS NOT NULL),
     w AS (SELECT 'all' AS win, * FROM s
           UNION ALL
           SELECT '90d', * FROM s WHERE target_day_sgt > (SELECT max(target_day_sgt) FROM serving.score) - 90)
SELECT win, source, lead_d, season, bin, count(*) AS n, avg(p_ge_1) AS p_mean, avg(y_ge_1) AS freq
FROM w GROUP BY win, source, lead_d, ROLLUP (season), bin;
CREATE UNIQUE INDEX IF NOT EXISTS reliability_key ON web.reliability (win, source, lead_d, coalesce(season, 'all'), bin);

-- Kỹ năng mới nhất (cửa sổ 30 ngày) và kỹ năng toàn bộ theo nguồn × hạn
CREATE MATERIALIZED VIEW IF NOT EXISTS web.skill_summary AS
WITH last AS (SELECT source, lead_d, max(window_end) AS window_end FROM serving.skill_rolling GROUP BY 1, 2),
     tot AS (SELECT source, lead_d, count(*) AS n, avg(brier) AS brier, avg(brier_clim) AS brier_clim,
                    avg(brier_10) AS brier_10, avg(brier_clim_10) AS brier_clim_10,
                    avg(brier_25) AS brier_25, avg(brier_clim_25) AS brier_clim_25, avg(abs_err) AS mae,
                    min(target_day_sgt) AS day_min, max(target_day_sgt) AS day_max
             FROM serving.score GROUP BY 1, 2)
SELECT t.source, t.lead_d, t.n, t.day_min, t.day_max, t.mae,
       1 - t.brier / nullif(t.brier_clim, 0) AS bss_all,
       1 - t.brier_10 / nullif(t.brier_clim_10, 0) AS bss10_all,
       1 - t.brier_25 / nullif(t.brier_clim_25, 0) AS bss25_all,
       r.window_end, r.bss AS bss_30d, r.auc AS auc_30d, r.n AS n_30d
FROM tot t LEFT JOIN last l USING (source, lead_d)
LEFT JOIN serving.skill_rolling r ON r.source = l.source AND r.lead_d = l.lead_d AND r.window_end = l.window_end;
CREATE UNIQUE INDEX IF NOT EXISTS skill_summary_key ON web.skill_summary (source, lead_d);

-- Climatology tháng (trung bình nhiều năm) theo trạm, từ history_station_month (năm đủ ≥ 20 ngày có nhãn trong tháng)
CREATE OR REPLACE VIEW web.station_month_clim AS
SELECT station_id, month, count(*) AS n_years, avg(rain_mm) AS rain_mm, avg(wet_days)::float8 AS wet_days
FROM serving.history_station_month WHERE n_days >= 20 GROUP BY station_id, month;

-- Vận hành (trang /admin)
CREATE OR REPLACE VIEW web.ops_cycles AS
SELECT kind, started, finished, seconds, status, detail FROM serving.pipeline_run WHERE started > now() - interval '7 days';

CREATE OR REPLACE VIEW web.ops_freshness AS
SELECT (SELECT max(event_time) FROM serving.obs_latest) AS obs_latest_event,
       (SELECT max(updated_at) FROM serving.obs_latest) AS obs_latest_updated,
       (SELECT max(event_time) FROM serving.obs_5min) AS obs_5min_event,
       (SELECT max(issue_date_sgt) FROM serving.forecast) AS forecast_issue,
       (SELECT max(day_sgt) FROM serving.obs_daily WHERE is_final) AS obs_final_day,
       (SELECT max(started) FROM serving.pipeline_run WHERE kind = 'cycle' AND status = 'ok') AS last_ok_cycle,
       (SELECT max(synced_at) FROM serving.sync_state) AS last_sync;

GRANT SELECT ON ALL TABLES IN SCHEMA web TO rf_reader;
GRANT SELECT ON serving.model_registry TO rf_reader;

-- Sức khỏe bản chính (trang /admin/models): ECE 30 ngày theo ngưỡng (10 khoảng xác suất) và số ngày BSS âm liên tiếp
-- gần nhất (BSS ngày ≥ 1 mm của nguồn <CURRENT>_latest và _parity). Cảnh báo khi ECE > 0,05 hoặc ≥ 14 ngày BSS âm liền.
CREATE OR REPLACE VIEW web.model_health AS
WITH cur AS (SELECT model_version FROM serving.model_registry WHERE role = 'current' LIMIT 1),
     s AS (SELECT sc.* FROM serving.score sc, cur
           WHERE sc.source IN (cur.model_version || '_latest', cur.model_version || '_parity')
             AND sc.target_day_sgt > (SELECT max(target_day_sgt) FROM serving.score) - 30),
     long AS (SELECT source, 1 AS threshold_mm, p_ge_1 AS p, y_ge_1::int AS y FROM s WHERE p_ge_1 IS NOT NULL
              UNION ALL SELECT source, 10, p_ge_10, y_ge_10::int FROM s WHERE p_ge_10 IS NOT NULL
              UNION ALL SELECT source, 25, p_ge_25, y_ge_25::int FROM s WHERE p_ge_25 IS NOT NULL),
     bins AS (SELECT source, threshold_mm, least(floor(p * 10), 9) AS b, count(*) AS n, avg(p) AS p, avg(y) AS f
              FROM long GROUP BY 1, 2, 3),
     ece AS (SELECT source, threshold_mm, sum(n * abs(p - f)) / sum(n) AS ece_30d, sum(n)::int AS n_30d
             FROM bins GROUP BY 1, 2),
     daily AS (SELECT sc.source, sc.target_day_sgt, 1 - sum(sc.brier) / nullif(sum(sc.brier_clim), 0) AS bss
               FROM serving.score sc, cur
               WHERE sc.source IN (cur.model_version || '_latest', cur.model_version || '_parity')
                 AND sc.target_day_sgt > (SELECT max(target_day_sgt) FROM serving.score) - 60
               GROUP BY 1, 2),
     lastpos AS (SELECT source, max(target_day_sgt) FILTER (WHERE bss >= 0) AS last_ok, max(target_day_sgt) AS last_day
                 FROM daily GROUP BY 1),
     neg AS (SELECT l.source, (SELECT count(*) FROM daily d WHERE d.source = l.source
                                AND d.target_day_sgt > coalesce(l.last_ok, '1900-01-01'::date))::int AS neg_days
             FROM lastpos l)
SELECT e.source, e.threshold_mm, e.ece_30d, e.n_30d, n.neg_days,
       CASE WHEN e.ece_30d > 0.05 OR n.neg_days >= 14 THEN 'warn' ELSE 'ok' END AS status
FROM ece e JOIN neg n USING (source);
GRANT SELECT ON web.model_health TO rf_reader;
