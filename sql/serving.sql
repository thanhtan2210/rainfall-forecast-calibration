-- Lớp phục vụ trên Postgres (database `rainfall`), chạy bởi rf_writer; chạy lại nhiều lần an toàn.
-- Bản chính vẫn là Delta (data/delta); các bảng dữ liệu (obs_daily, forecast, score, skill_rolling) do
-- rainfall.serving.sync_postgres tạo theo schema Delta và thay theo partition tháng. Ở đây chỉ có schema, quyền và bảng phụ.
CREATE SCHEMA IF NOT EXISTS serving;
CREATE SCHEMA IF NOT EXISTS web;                -- để dành cho phần web

GRANT USAGE ON SCHEMA serving TO rf_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA serving TO rf_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA serving GRANT SELECT ON TABLES TO rf_reader;

CREATE TABLE IF NOT EXISTS serving.sync_state (
    table_name    text PRIMARY KEY,
    delta_version bigint NOT NULL,
    n_rows        bigint NOT NULL,
    synced_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS serving.dim_station (
    station_id   text PRIMARY KEY,
    station_name text,
    lat          double precision,
    lon          double precision,
    updated_at   timestamptz NOT NULL DEFAULT now()
);

-- Một dòng cho mỗi chu kỳ (data/logs/cycle.jsonl của rainfall.streaming.streaming_cycle) và mỗi lần đồng bộ.
CREATE TABLE IF NOT EXISTS serving.pipeline_run (
    started  timestamptz NOT NULL,
    kind     text NOT NULL,                    -- 'cycle' | 'sync'
    finished timestamptz,
    seconds  double precision,
    status   text NOT NULL,
    detail   jsonb,
    PRIMARY KEY (kind, started)
);

-- Cảnh báo mưa lớn (rainfall.serving.alert_heavy_rain ghi trực tiếp, không qua Delta). Một dòng cho mỗi (trạm, mức, đợt mưa).
CREATE TABLE IF NOT EXISTS serving.alert (
    station_id    text NOT NULL,
    level         text NOT NULL,
    episode_start timestamptz NOT NULL,
    event_time    timestamptz NOT NULL,          -- mốc 5 phút vượt ngưỡng
    window_min    integer NOT NULL,
    rain_mm       double precision NOT NULL,
    threshold_mm  double precision NOT NULL,
    detected_time timestamptz NOT NULL,          -- detected_time − event_time = độ trễ phát hiện
    status        text NOT NULL,                 -- 'live' | 'late'
    PRIMARY KEY (station_id, level, episode_start)
);
CREATE INDEX IF NOT EXISTS alert_event_time ON serving.alert (event_time);

-- Cụm trạm theo chế độ mưa (rainfall.model.station_clusters → data/gold/station_cluster); thay toàn bộ mỗi lần đồng bộ.
CREATE TABLE IF NOT EXISTS serving.station_cluster (
    station_id   text PRIMARY KEY,
    cluster      integer NOT NULL,
    k            integer NOT NULL,
    silhouette   double precision,
    n_days       bigint,
    wet_freq     double precision,
    mean_rain_mm double precision,
    method       text
);

-- Mưa mới nhất của mỗi trạm (rainfall.serving.alert_heavy_rain, cập nhật mỗi ~30 giây) cho trang "mưa hiện tại" của web.
CREATE TABLE IF NOT EXISTS serving.obs_latest (
    station_id text PRIMARY KEY,
    event_time timestamptz NOT NULL,           -- mốc 5 phút mới nhất
    rain_5min  double precision,
    rain_1h    double precision,
    rain_3h    double precision,
    rain_24h   double precision,
    today_sgt  date,
    rain_today double precision,               -- từ 00:00 SGT của today_sgt
    updated_at timestamptz NOT NULL
);

-- Dự báo theo vùng (rainfall.serving.region_forecast, sau bản tin 08:00 SGT): P(≥ ngưỡng ở ít nhất một trạm của vùng).
CREATE TABLE IF NOT EXISTS serving.forecast_region (
    issue_date_sgt date NOT NULL,
    target_day_sgt date NOT NULL,
    lead_d         integer NOT NULL,
    region         text NOT NULL,              -- north | south | east | west | central
    model_version  text NOT NULL,
    n_stations     integer NOT NULL,
    p_ge_1         double precision,
    p_ge_10        double precision,
    p_ge_25        double precision,
    clim_ge_1      double precision,           -- tần suất cùng tháng của vùng (train) — tham chiếu BSS
    clim_ge_10     double precision,
    clim_ge_25     double precision,
    created_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (issue_date_sgt, target_day_sgt, region, model_version)
);
GRANT SELECT ON serving.forecast_region TO rf_reader;
