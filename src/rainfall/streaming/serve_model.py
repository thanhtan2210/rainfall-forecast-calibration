"""Mô hình cho job áp mô hình (streaming_serve_score): đọc model.json / climatology.json của CURRENT và các bản SHADOW,
dựng biểu thức Spark SQL (chuẩn hóa + tuyến tính, đầu ra 10/25 mm) và climatology theo (trạm, ngày trong năm)."""
import json
import sys
from pathlib import Path

from pyspark.sql import functions as F

from rainfall.common.config import THRESHOLDS

TRAIN_HINT = ("Mô hình không nằm trong git (models/ bị gitignore). Dựng lại trên host, từ gốc repo:\n"
              "  python -m rainfall.model.train_model          # → models/cal-v1-pooled/CURRENT + <phiên bản>/model.json, climatology.json\n"
              "(cần data/gold/training_set và data/gold/obs_rain_daily: xem docs/operations/streaming_setup.md mục 11.1)")


def load_model(model_dir: Path, version: str | None) -> tuple[dict, dict]:
    cur = model_dir / "CURRENT"
    if version is None and not cur.exists():
        sys.exit(f"LỖI: không thấy {cur}.\n{TRAIN_HINT}")
    version = version or cur.read_text(encoding="utf-8").strip()
    missing = [f for f in ("model.json", "climatology.json") if not (model_dir / version / f).exists()]
    if missing:
        sys.exit(f"LỖI: thiếu {', '.join(missing)} trong {model_dir / version}.\n{TRAIN_HINT}")
    m = json.loads((model_dir / version / "model.json").read_text(encoding="utf-8"))
    c = json.loads((model_dir / version / "climatology.json").read_text(encoding="utf-8"))
    return m, c


class ModelSet:
    """CURRENT + SHADOW: model, clim, MODELS, LEADS, mv, shadows, mge; with_clim / lin / heads_p như trước khi tách."""

    def __init__(self, spark, model_dir: str, model_version: str | None, shadow_versions: list[str] | None):
        self.spark = spark
        model, clim = load_model(Path(model_dir), model_version)
        MODELS, LEADS, mv = model["models"], model["leads"], model["model_version"]
        sfile = Path(model_dir) / "SHADOW"
        sv = shadow_versions if shadow_versions is not None else (
            sfile.read_text(encoding="utf-8").split() if sfile.exists() else [])
        shadows = [load_model(Path(model_dir), v) for v in sv if v != mv]
        for m_, _ in [(model, clim)] + shadows:
            assert m_["models"] == MODELS and m_["leads"] == LEADS, f"{m_['model_version']}: khác tập mô hình / hạn"
            assert m_["features"] == ([f"log1p_fcst_{m}" for m in MODELS] + ["sin_month", "cos_month", "log1p_obs_rain_24h",
                                      "log1p_obs_rain_72h", "log1p_obs_rain_168h", "obs_missing"]
                                      + [f"lead_d_{l}" for l in LEADS]), f"{m_['model_version']}: thứ tự feature khác bản job hỗ trợ"
        # tham chiếu BSS 10/25 mm: tần suất theo tháng của bản đầu tiên có monthly_ge
        mge = next((c_["monthly_ge"] for _, c_ in [(model, clim)] + shadows if "monthly_ge" in c_), None)
        self.model, self.clim, self.MODELS, self.LEADS, self.mv = model, clim, MODELS, LEADS, mv
        self.shadows, self.mge = shadows, mge
        self.ctabs = {mv: self.clim_tables(clim), **{m_["model_version"]: self.clim_tables(c_) for m_, c_ in shadows}}

    def clim_tables(self, c):
        """climatology.json → (trạm, chỉ số ngày trong năm nhuận) và bản gộp trạm."""
        spark = self.spark
        cs = [(s, k, float(c["win_n"][i][k]), float(c["win_wet"][i][k]), float(c["win_rain"][i][k]))
              for i, s in enumerate(c["stations"]) for k in range(366)]
        return (spark.createDataFrame(cs, "station_id string, doy int, cn double, cwet double, crain double").cache(),
                spark.createDataFrame([(k, float(c["pooled_n"][k]), float(c["pooled_wet"][k]), float(c["pooled_rain"][k]))
                                       for k in range(366)], "doy int, pn double, pwet double, prain double").cache(),
                c["min_n"])

    def with_clim(self, df, day_col, version=None):
        """Thêm p_clim, pred_clim_mm như baseline.Clim.predict('smooth') (climatology của bản `version`, mặc định CURRENT)."""
        clim_st, clim_pool, min_n = self.ctabs[version or self.mv]
        df = df.withColumn("doy", F.datediff(F.make_date(F.lit(2000), F.month(day_col), F.dayofmonth(day_col)),
                                             F.lit("2000-01-01").cast("date")))
        df = df.join(F.broadcast(clim_st), ["station_id", "doy"], "left").join(F.broadcast(clim_pool), ["doy"], "left")
        use = F.coalesce(F.col("cn"), F.lit(0.0)) >= min_n
        return (df.withColumn("p_clim", F.when(use, F.col("cwet") / F.col("cn")).otherwise(F.col("pwet") / F.col("pn")))
                .withColumn("pred_clim_mm", F.when(use, F.col("crain") / F.col("cn")).otherwise(F.col("prain") / F.col("pn")))
                .drop("doy", "cn", "cwet", "crain", "pn", "pwet", "prain"))

    def lin(self, cols, coef, intercept, m_=None):
        """Σ coef_i · (x_i − mean_i) / scale_i + intercept."""
        m_ = m_ or self.model
        acc = F.lit(float(intercept))
        for c, w, mu, sd in zip(cols, coef, m_["scaler_mean"], m_["scaler_scale"]):
            acc = acc + F.lit(float(w)) * ((c - F.lit(float(mu))) / F.lit(float(sd)))
        return acc

    def heads_p(self, feats, m_):
        """p_ge_10, p_ge_25 từ `heads` của model.json (NULL nếu bản không có ngưỡng đó)."""
        lin = self.lin
        h = m_.get("heads", {})
        return {t: (1.0 / (1.0 + F.exp(-lin(feats, h[str(t)]["logit_coef"], h[str(t)]["logit_intercept"], m_)))
                    if str(t) in h else F.lit(None).cast("double")) for t in THRESHOLDS}
