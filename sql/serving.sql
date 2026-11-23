-- Lớp phục vụ trên Postgres (database `rainfall`), chạy bởi rf_writer; chạy lại nhiều lần an toàn.
-- Bản chính vẫn là Delta (data/delta); các bảng dữ liệu (obs_daily, forecast, score, skill_rolling) do
-- scripts/sync_postgres.py tạo theo schema Delta và thay theo partition tháng. Ở đây chỉ có schema, quyền và bảng phụ.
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

-- Một dòng cho mỗi chu kỳ (data/logs/cycle.jsonl của scripts/streaming_cycle.py) và mỗi lần đồng bộ.
CREATE TABLE IF NOT EXISTS serving.pipeline_run (
    started  timestamptz NOT NULL,
    kind     text NOT NULL,                    -- 'cycle' | 'sync'
    finished timestamptz,
    seconds  double precision,
    status   text NOT NULL,
    detail   jsonb,
    PRIMARY KEY (kind, started)
);
