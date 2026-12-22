-- Lớp phục vụ Việt Nam (database `rainfall`, schema riêng `serving_vn`), chạy bởi rf_writer; chạy lại nhiều lần an toàn.
-- Chỉ thêm mới, không đụng schema `serving` của Singapore. rainfall.vn.serve_forecast ghi các bảng này.
-- Ngày mưa D = 19:00 hôm trước → 19:00 ngày D giờ Việt Nam (12Z → 12Z); phát hành 19:00 giờ Việt Nam ngày D − lead_d.
CREATE SCHEMA IF NOT EXISTS serving_vn;

GRANT USAGE ON SCHEMA serving_vn TO rf_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA serving_vn TO rf_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA serving_vn GRANT SELECT ON TABLES TO rf_reader;

CREATE TABLE IF NOT EXISTS serving_vn.station (
    wmo        text PRIMARY KEY,
    name       text NOT NULL,
    lat        double precision NOT NULL,
    lon        double precision NOT NULL,
    elev_m     double precision,
    region     text NOT NULL,                       -- bac | trung | nam
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- Mưa 24 giờ đo tại trạm (SYNOP nhóm 7RRRR lúc 12Z). Không có dòng = trạm không báo (không phải 0 mm).
CREATE TABLE IF NOT EXISTS serving_vn.obs_daily (
    wmo        text NOT NULL,
    day        date NOT NULL,
    rain_mm    double precision NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (wmo, day)
);

-- Dự báo: một dòng cho mỗi (phát hành, trạm, ngày mưa, ngưỡng). decision: rain | dry | uncertain.
CREATE TABLE IF NOT EXISTS serving_vn.forecast (
    issue_date    date NOT NULL,
    wmo           text NOT NULL,
    target_day    date NOT NULL,
    lead_d        integer NOT NULL,
    threshold_mm  integer NOT NULL,
    model_version text NOT NULL,
    p             double precision NOT NULL,        -- xác suất mưa ≥ ngưỡng (trung bình LR và GB)
    p_lr          double precision NOT NULL,
    p_gb          double precision NOT NULL,
    conclusion_cut double precision NOT NULL,       -- max(p, 1 − p) ≥ mức này mới kết luận
    decision      text NOT NULL CHECK (decision IN ('rain', 'dry', 'uncertain')),
    fcst_mean_mm  double precision,                 -- mưa dự báo thô, trung bình các mô hình
    created_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (issue_date, wmo, target_day, threshold_mm, model_version)
);
CREATE INDEX IF NOT EXISTS forecast_target_idx ON serving_vn.forecast (target_day, lead_d);

-- Chấm điểm khi đã có số đo: một dòng cho mỗi dự báo đã chấm.
CREATE TABLE IF NOT EXISTS serving_vn.score (
    issue_date    date NOT NULL,
    wmo           text NOT NULL,
    target_day    date NOT NULL,
    lead_d        integer NOT NULL,
    threshold_mm  integer NOT NULL,
    model_version text NOT NULL,
    rain_mm       double precision NOT NULL,
    observed      boolean NOT NULL,                 -- rain_mm ≥ ngưỡng
    correct       boolean NOT NULL,                 -- (p ≥ 0,5) = observed, tính trên mọi ngày
    decided       boolean NOT NULL,                 -- decision <> 'uncertain'
    raw_correct   boolean,                          -- (fcst_mean_mm ≥ ngưỡng) = observed
    scored_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (issue_date, wmo, target_day, threshold_mm, model_version)
);
CREATE INDEX IF NOT EXISTS score_target_idx ON serving_vn.score (target_day, lead_d, threshold_mm);

-- Một dòng cho mỗi lần chạy rainfall.vn.serve_forecast.
CREATE TABLE IF NOT EXISTS serving_vn.run (
    started   timestamptz PRIMARY KEY,
    finished  timestamptz,
    status    text NOT NULL,
    detail    jsonb
);

GRANT SELECT ON ALL TABLES IN SCHEMA serving_vn TO rf_reader;

-- Model đang/đã dùng: meta.json (ngưỡng kết luận, kết quả CV) và holdout.json (kiểm tra cuối) cho trang chấm điểm web.
CREATE TABLE IF NOT EXISTS serving_vn.model (
    version    text PRIMARY KEY,
    meta       jsonb NOT NULL,
    holdout    jsonb,
    updated_at timestamptz NOT NULL DEFAULT now()
);
GRANT SELECT ON serving_vn.model TO rf_reader;
