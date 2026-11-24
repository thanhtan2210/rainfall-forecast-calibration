"""Spark Structured Streaming: áp mô hình → gold.forecast_out; chấm điểm → gold.scores, gold.skill_rolling.

Theo docs/data_flows.md mục 6.3, 6.4, 7 (Q1–Q3). Một SparkSession, hai query (cùng container với giới hạn 2300 MB nên không
tách thành hai JVM):

  Q1 áp mô hình — đọc Change Data Feed của gold.fcst_nwp_daily (selection = parity); với mỗi ngày phát hành I bị chạm:
     lưới (mọi trạm của station_cell_map × hạn 1..7). station_active = trạm có mốc 5 phút trong 30 ngày trước mốc cắt quan
     trắc; trạm không hoạt động vẫn có dự báo (obs_missing = 1) vì có thể báo số liệu lại trước ngày mục tiêu và khi đó
     được chấm điểm như batch (gold.training_set không lọc theo trạm hoạt động); dashboard mặc định ẩn các trạm này.
     Feature giống rainfall.batch.build_training_set + rainfall.model.baseline:features:
       - dự báo: gold.fcst_nwp_daily (parity, is_complete) qua station_cell_map (has_forecast_data) → fcst_<m>_mm;
       - quan trắc: silver.obs_rain_hourly, tổng 24/72/168 giờ kết thúc 07:00 SGT ngày I (mốc cắt = 08:00 − 10 phút,
         giờ tròn cuối ≤ mốc cắt), làm tròn 3 chữ số, NULL khi không có giờ nào.
     Hạn 1–5 có ≥ 1 mô hình: cal-v1-pooled đọc từ models/ (model.json; biểu thức SQL, không cần numpy) → P(mưa ≥ 1 mm),
     lượng trung vị, lượng kỳ vọng (smearing), confidence = normal. Hạn 6–7, hoặc không có mô hình nào: "raw-clim-shrink-v1"
     — P = w·(tỷ lệ mô hình ≥ 1 mm) + (1 − w)·P_clim, lượng = w·trung bình mô hình + (1 − w)·lượng_clim, w = 0,3 (chưa
     tinh chỉnh; không có mô hình → climatology), confidence = low. Climatology = clim-smooth (short) lưu cùng mô hình.
     Một hàng (trạm, I, hạn) chỉ được ghi khi đủ dữ liệu: max event_time của silver.fcst_nwp_hourly ≥ cuối ngày mục tiêu
     (16:00Z) và max event_time của silver.obs_rain_5min ≥ mốc cắt. Ghi MỘT LẦN (MERGE chỉ insert): bản đã phát hành không
     bị ghi đè, mô hình mới thêm hàng với model_version mới (mục 7).
  Q2 chấm điểm — hợp Change Data Feed của gold.obs_rain_daily (ngày vừa chốt/sửa) và gold.forecast_out (dự báo mới) thành
     tập (trạm, ngày mục tiêu D); với mỗi khóa có nhãn is_final AND is_label_valid: ghép mọi dự báo cho D trong
     gold.forecast_out (source = <model_version>_parity) và dự báo thô gold.fcst_nwp_daily qua station_cell_map
     (source = raw_<mô hình>_parity, P = 1 nếu ≥ 1 mm) → gold.scores (xóa rồi ghi lại các khóa bị chạm; khóa mất nhãn hợp
     lệ thì mất điểm). Rồi tính lại gold.skill_rolling (window_end, source, lead_d): Brier, BSS so với climatology,
     ROC AUC (Mann–Whitney, hạng trung bình khi trùng — như sklearn) trên 30 ngày mục tiêu kết thúc ở window_end, cho mọi
     window_end ∈ [D, D + 29] bị chạm.
     Kèm dự báo NEA (gold.fcst_nea_daily, rainfall.streaming.streaming_fcst_nea): source = nea_4d (lead 1–4) / nea_24h (lead 1),
     trạm nhận dự báo của vùng gần nhất; P ∈ {0, 1}. Query thứ ba `score_nea` chấm lại khi dự báo NEA đến sau nhãn (backfill).

  selection = latest (Q2, chỉ để so sánh): Q1 áp CURRENT (và shrink hạn 6–7) lên gold.fcst_nwp_daily selection = latest
     → hàng forecast_out selection = latest, nguồn điểm <model_version>_latest; nguồn thô raw_<m>_latest.
  Hạn 6–7 của bản song song có `far` (train_model.py): method = cal-far, P từ logistic hạn xa; lượng như shrink.
  Mô hình chạy song song (models/cal-v1-pooled/SHADOW, rainfall.model.train_model --shadow): Q1 ghi thêm hàng hạn 1–5 với
     model_version của từng bản (p_clim theo climatology của chính bản đó); Q2 chấm như mọi nguồn khác. Tham chiếu BSS
     (brier_clim) của MỌI nguồn vẫn là climatology của CURRENT để so được với nhau.
  Ngưỡng 10 / 25 mm: p_ge_10, p_ge_25 từ `heads` của model.json (NULL nếu bản không có, và ở hạn 6–7); điểm brier_10/25,
     tham chiếu = tần suất theo tháng (climatology.json `monthly_ge` của bản đầu tiên có); skill_rolling bss_10/25.
     Nguồn raw_*: P = 1 nếu dự báo ≥ ngưỡng; NEA: NULL.

  spark-submit ... streaming_serve_score.py [--trigger available-now|1 minute] [--reset] [--model-version ...]
                   [--shadow-versions v ...] [--serve-from YYYY-MM-DD]   # áp lại mọi ngày phát hành ≥ ngày (chỉ thêm hàng)
Với available-now hai query chạy lần lượt (Q1 xong mới Q2) để Q2 thấy mọi dự báo Q1 vừa ghi.
"""
import argparse
import json
import math
import shutil
import sys
import time
from datetime import timedelta
from pathlib import Path

from delta.tables import DeltaTable
from pyspark.sql import SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql import types as T

from rainfall.common.config import ROLL_DAYS, SHRINK_VERSION, SHRINK_W, THRESHOLDS
from rainfall.common.config import SGT_ZONE as SGT

ACTIVE_DAYS = 30
OBS_CUTOFF_MIN = 10


TRAIN_HINT = ("Mô hình không nằm trong git (models/ bị gitignore). Dựng lại trên host, từ gốc repo:\n"
              "  python -m rainfall.model.train_model          # → models/cal-v1-pooled/CURRENT + <phiên bản>/model.json, climatology.json\n"
              "(cần data/gold/training_set và data/gold/obs_rain_daily: xem docs/streaming_setup.md mục 11.1)")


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


def create_tables(spark, base: Path, models: list[str]) -> dict[str, str]:
    p = {"fo": f"{base}/gold/forecast_out", "sc": f"{base}/gold/scores", "sk": f"{base}/gold/skill_rolling"}
    ts, st, dt, i, d, lg = T.TimestampType(), T.StringType(), T.DateType(), T.IntegerType(), T.DoubleType(), T.LongType()

    def create(path, cols, part, cdf=False):
        t = DeltaTable.createIfNotExists(spark).location(path)
        for name, typ in cols:
            t = t.addColumn(name, typ)
        if cdf:
            t = t.property("delta.enableChangeDataFeed", "true")
        t.partitionedBy(part).execute()

    create(p["fo"], [("station_id", st), ("station_name", st), ("station_lat", d), ("station_lon", d),
                     ("issue_time", ts), ("issue_date_sgt", dt), ("target_day_sgt", dt), ("lead_d", i), ("selection", st),
                     ("model_version", st), ("method", st), ("p_ge_1", d), ("pred_mm", d), ("pred_median_mm", d),
                     ("p_clim", d), ("pred_clim_mm", d), ("confidence", st), ("n_models", i), ("station_active", T.BooleanType())]
           + [(f"fcst_{m}_mm", d) for m in models]
           + [("obs_rain_24h", d), ("obs_rain_72h", d), ("obs_rain_168h", d), ("created_time", ts), ("issue_month", st)],
           "issue_month", cdf=True)
    create(p["sc"], [("station_id", st), ("target_day_sgt", dt), ("source", st), ("lead_d", i), ("issue_date_sgt", dt),
                     ("model_version", st), ("p_ge_1", d), ("pred_mm", d), ("pred_median_mm", d), ("obs_mm", d),
                     ("y_ge_1", d), ("err", d), ("abs_err", d), ("brier", d), ("p_clim", d), ("brier_clim", d),
                     ("scored_time", ts), ("month", st)], "month")
    def ensure_cols(path, cols):     # bảng tạo trước khi có cột mới → ALTER TABLE ADD COLUMNS
        have = set(spark.read.format("delta").load(path).columns)
        add = [f"{n} {t.simpleString()}" for n, t in cols if n not in have]
        if add:
            spark.sql(f"ALTER TABLE delta.`{path}` ADD COLUMNS ({', '.join(add)})")

    create(p["sk"], [("window_end", dt), ("window_days", i), ("source", st), ("lead_d", i), ("n", lg), ("n_pos", lg),
                     ("brier", d), ("brier_clim", d), ("bss", d), ("auc", d), ("mae", d), ("updated_time", ts),
                     ("month", st)], "month")
    ensure_cols(p["fo"], [(f"p_ge_{t}", d) for t in THRESHOLDS])
    ensure_cols(p["sc"], [(f"{c}_{t}", d) for t in THRESHOLDS for c in ("p_ge", "y_ge", "brier", "p_clim", "brier_clim")])
    ensure_cols(p["sk"], [(f"{c}_{t}", typ) for t in THRESHOLDS
                          for c, typ in (("n_pos", lg), ("brier", d), ("brier_clim", d), ("bss", d))])
    return p


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--delta-dir", default="/data/delta")
    ap.add_argument("--model-dir", default="/models/cal-v1-pooled")
    ap.add_argument("--model-version", help="mặc định: models/cal-v1-pooled/CURRENT")
    ap.add_argument("--shadow-versions", nargs="*", help="mặc định: các dòng của models/cal-v1-pooled/SHADOW")
    ap.add_argument("--serve-from", help="áp lại (chỉ thêm hàng còn thiếu) mọi ngày phát hành ≥ ngày này trước khi chạy query")
    ap.add_argument("--cellmap", default="/data/ref/station_cell_map")
    ap.add_argument("--checkpoint-dir", default="/data/delta/_checkpoints")
    ap.add_argument("--trigger", default="1 minute", help="'available-now' hoặc chu kỳ, vd '1 minute'")
    ap.add_argument("--reset", action="store_true", help="xóa checkpoint và ba bảng forecast_out/scores/skill_rolling")
    return ap.parse_args(argv)


def run(spark: SparkSession, args: argparse.Namespace) -> dict:
    """Áp mô hình + chấm điểm. Trả về thống kê để streaming_cycle.py ghi log."""
    stats = {"serve_batches": 0, "forecasts_new": 0, "score_batches": 0, "score_keys": 0}
    base = Path(args.delta_dir)
    ck = {"serve": f"{args.checkpoint_dir}/serve", "score": f"{args.checkpoint_dir}/score",
          "score_nea": f"{args.checkpoint_dir}/score_nea"}
    if args.reset:
        for sub in ("gold/forecast_out", "gold/scores", "gold/skill_rolling"):
            shutil.rmtree(base / sub, ignore_errors=True)
        for c in ck.values():
            shutil.rmtree(c, ignore_errors=True)
    model, clim = load_model(Path(args.model_dir), args.model_version)
    MODELS, LEADS, mv = model["models"], model["leads"], model["model_version"]
    sfile = Path(args.model_dir) / "SHADOW"
    sv = args.shadow_versions if args.shadow_versions is not None else (
        sfile.read_text(encoding="utf-8").split() if sfile.exists() else [])
    shadows = [load_model(Path(args.model_dir), v) for v in sv if v != mv]
    for m_, _ in [(model, clim)] + shadows:
        assert m_["models"] == MODELS and m_["leads"] == LEADS, f"{m_['model_version']}: khác tập mô hình / hạn"
        assert m_["features"] == ([f"log1p_fcst_{m}" for m in MODELS] + ["sin_month", "cos_month", "log1p_obs_rain_24h",
                                  "log1p_obs_rain_72h", "log1p_obs_rain_168h", "obs_missing"]
                                  + [f"lead_d_{l}" for l in LEADS]), f"{m_['model_version']}: thứ tự feature khác bản job hỗ trợ"
    # tham chiếu BSS 10/25 mm: tần suất theo tháng của bản đầu tiên có monthly_ge
    mge = next((c_["monthly_ge"] for _, c_ in [(model, clim)] + shadows if "monthly_ge" in c_), None)

    paths = create_tables(spark, base, MODELS)
    src = {"fd": f"{base}/gold/fcst_nwp_daily", "sf": f"{base}/silver/fcst_nwp_hourly", "od": f"{base}/gold/obs_rain_daily",
           "s5": f"{base}/silver/obs_rain_5min", "sh": f"{base}/silver/obs_rain_hourly"}
    cellmap = spark.read.parquet(args.cellmap).where("has_forecast_data").cache()
    stations = (cellmap.groupBy("station_id")
                .agg(F.first("station_name").alias("station_name"), F.first("station_lat").alias("station_lat"),
                     F.first("station_lon").alias("station_lon")).cache())
    # trạm → vùng dự báo NEA 24 giờ (tâm vùng gần nhất); 'all' (dự báo 4 ngày toàn đảo) khớp mọi trạm
    from rainfall.common import nea_forecast
    st_reg = spark.createDataFrame(
        [(r[0], min(nea_forecast.REGION_CENTROIDS, key=lambda g: (nea_forecast.REGION_CENTROIDS[g][0] - r[1]) ** 2
                    + (nea_forecast.REGION_CENTROIDS[g][1] - r[2]) ** 2))
         for r in stations.select("station_id", "station_lat", "station_lon").collect()],
        "station_id string, region string").cache()
    nea_path = f"{base}/gold/fcst_nea_daily"
    has_nea = DeltaTable.isDeltaTable(spark, nea_path)

    def nea_for(df_reg):
        """dòng gold.fcst_nea_daily (có cột region) → theo trạm."""
        return (df_reg.join(F.broadcast(st_reg.withColumnRenamed("region", "st_region")),
                            (F.col("region") == F.col("st_region")) | (F.col("region") == "all"))
                .drop("st_region"))

    def clim_tables(c):
        """climatology.json → (trạm, chỉ số ngày trong năm nhuận) và bản gộp trạm."""
        cs = [(s, k, float(c["win_n"][i][k]), float(c["win_wet"][i][k]), float(c["win_rain"][i][k]))
              for i, s in enumerate(c["stations"]) for k in range(366)]
        return (spark.createDataFrame(cs, "station_id string, doy int, cn double, cwet double, crain double").cache(),
                spark.createDataFrame([(k, float(c["pooled_n"][k]), float(c["pooled_wet"][k]), float(c["pooled_rain"][k]))
                                       for k in range(366)], "doy int, pn double, pwet double, prain double").cache(),
                c["min_n"])

    ctabs = {mv: clim_tables(clim), **{m_["model_version"]: clim_tables(c_) for m_, c_ in shadows}}

    def with_clim(df, day_col, version=mv):
        """Thêm p_clim, pred_clim_mm như baseline.Clim.predict('smooth') (climatology của bản `version`)."""
        clim_st, clim_pool, min_n = ctabs[version]
        df = df.withColumn("doy", F.datediff(F.make_date(F.lit(2000), F.month(day_col), F.dayofmonth(day_col)),
                                             F.lit("2000-01-01").cast("date")))
        df = df.join(F.broadcast(clim_st), ["station_id", "doy"], "left").join(F.broadcast(clim_pool), ["doy"], "left")
        use = F.coalesce(F.col("cn"), F.lit(0.0)) >= min_n
        return (df.withColumn("p_clim", F.when(use, F.col("cwet") / F.col("cn")).otherwise(F.col("pwet") / F.col("pn")))
                .withColumn("pred_clim_mm", F.when(use, F.col("crain") / F.col("cn")).otherwise(F.col("prain") / F.col("pn")))
                .drop("doy", "cn", "cwet", "crain", "pn", "pwet", "prain"))

    def lin(cols, coef, intercept, m_=model):
        """Σ coef_i · (x_i − mean_i) / scale_i + intercept."""
        acc = F.lit(float(intercept))
        for c, w, mu, sd in zip(cols, coef, m_["scaler_mean"], m_["scaler_scale"]):
            acc = acc + F.lit(float(w)) * ((c - F.lit(float(mu))) / F.lit(float(sd)))
        return acc

    def heads_p(feats, m_):
        """p_ge_10, p_ge_25 từ `heads` của model.json (NULL nếu bản không có ngưỡng đó)."""
        h = m_.get("heads", {})
        return {t: (1.0 / (1.0 + F.exp(-lin(feats, h[str(t)]["logit_coef"], h[str(t)]["logit_intercept"], m_)))
                    if str(t) in h else F.lit(None).cast("double")) for t in THRESHOLDS}

    def max_et(path):
        return spark.read.format("delta").load(path).agg(F.max("event_time")).first()[0]

    # ---------------- Q1: áp mô hình -----------------------------------------------------------------------------
    def serve(batch, batch_id: int) -> None:
        by_sel = {}
        for sel, d_ in batch.select("selection", "issue_date_sgt").distinct().collect():
            by_sel.setdefault(sel, []).append(d_)
        for sel in ("parity", "latest"):
            if by_sel.get(sel):
                serve_sel(sorted(by_sel[sel]), sel, batch_id)

    def serve_sel(issues, sel: str, batch_id: int) -> None:
        """Áp mô hình cho các ngày phát hành `issues` với dự báo selection = sel. Bản song song (SHADOW) chỉ chạy parity."""
        t0 = time.time()
        fmax, omax = max_et(src["sf"]), max_et(src["s5"])
        if fmax is None or omax is None:
            return
        iss = spark.createDataFrame([(x,) for x in issues], "issue_date_sgt date")
        iss = (iss.withColumn("issue_time", F.to_timestamp("issue_date_sgt"))                          # 00:00Z = 08:00 SGT
               .withColumn("cutoff", F.col("issue_time") - F.expr(f"INTERVAL {OBS_CUTOFF_MIN} MINUTES"))
               .withColumn("last_end_sgt", F.to_timestamp("issue_date_sgt") + F.expr("INTERVAL 7 HOURS")))  # giờ SGT
        s5 = spark.read.format("delta").load(src["s5"]).select("station_id", "event_time")
        active = (s5.join(F.broadcast(iss.select("issue_date_sgt", "cutoff")),
                          (s5.event_time <= F.col("cutoff")) & (s5.event_time > F.col("cutoff") - F.expr(f"INTERVAL {ACTIVE_DAYS} DAYS")))
                  .select("station_id", "issue_date_sgt").distinct().withColumn("station_active", F.lit(True)))
        grid = (F.broadcast(stations).crossJoin(F.broadcast(iss))
                .join(active, ["station_id", "issue_date_sgt"], "left")
                .withColumn("station_active", F.coalesce("station_active", F.lit(False)))
                .crossJoin(spark.range(1, 8).select(F.col("id").cast("int").alias("lead_d")))
                .withColumn("target_day_sgt", F.expr("date_add(issue_date_sgt, lead_d)"))
                .where((F.to_utc_timestamp(F.to_timestamp(F.date_add("target_day_sgt", 1)), SGT) <= F.lit(fmax))
                       & (F.col("cutoff") <= F.lit(omax))))
        fd = (spark.read.format("delta").load(src["fd"])
              .where((F.col("selection") == sel) & F.col("is_complete") & F.col("issue_date_sgt").isin(issues))
              .join(F.broadcast(cellmap.select("model", "cell_id", "station_id")), ["model", "cell_id"])
              .groupBy("station_id", "issue_date_sgt", "lead_d")
              .pivot("model", MODELS).agg(F.max("rain_mm")))
        for m in MODELS:
            fd = fd.withColumnRenamed(m, f"fcst_{m}_mm")
        sh = spark.read.format("delta").load(src["sh"]).select("station_id", "hour_start_sgt", "rain_mm")
        hw = sh.join(F.broadcast(iss.select("issue_date_sgt", "last_end_sgt")),
                     (sh.hour_start_sgt >= F.col("last_end_sgt") - F.expr("INTERVAL 168 HOURS"))
                     & (sh.hour_start_sgt < F.col("last_end_sgt")))
        obs = hw.groupBy("station_id", "issue_date_sgt").agg(*[
            F.round(F.sum(F.when(F.col("hour_start_sgt") >= F.col("last_end_sgt") - F.expr(f"INTERVAL {h} HOURS"),
                                 F.col("rain_mm"))), 3).alias(f"obs_rain_{h}h") for h in (24, 72, 168)])
        x0 = (grid.join(fd, ["station_id", "issue_date_sgt", "lead_d"], "left")
              .join(obs, ["station_id", "issue_date_sgt"], "left")).cache()
        x = with_clim(x0, "target_day_sgt")
        lf = [F.log1p(F.col(f"fcst_{m}_mm")) for m in MODELS]
        n_models = sum(F.when(F.col(f"fcst_{m}_mm").isNotNull(), 1).otherwise(0) for m in MODELS)
        rowmean = sum(F.coalesce(c, F.lit(0.0)) for c in lf) / n_models           # NULL khi n_models = 0 (chia 0)
        mo = F.month("target_day_sgt") / F.lit(12.0) * F.lit(2 * math.pi)
        miss = F.when(F.col("obs_rain_24h").isNull() | F.col("obs_rain_72h").isNull() | F.col("obs_rain_168h").isNull(),
                      1.0).otherwise(0.0)
        feats = ([F.coalesce(c, rowmean) for c in lf] + [F.sin(mo), F.cos(mo)]
                 + [F.log1p(F.coalesce(F.col(f"obs_rain_{h}h"), F.lit(0.0))) for h in (24, 72, 168)] + [miss]
                 + [F.when(F.col("lead_d") == l, 1.0).otherwise(0.0) for l in LEADS])
        logit = lin(feats, model["logit_coef"], model["logit_intercept"])
        pl = lin(feats, model["ols_coef"], model["ols_intercept"])
        frac = sum(F.when(F.col(f"fcst_{m}_mm") >= 1, 1.0).otherwise(0.0) for m in MODELS) / n_models
        fmean = sum(F.coalesce(F.col(f"fcst_{m}_mm"), F.lit(0.0)) for m in MODELS) / n_models
        use_cal = (F.col("lead_d") <= max(LEADS)) & (F.col("n_models") > 0)
        shrink_p = F.when(F.col("n_models") > 0, SHRINK_W * frac + (1 - SHRINK_W) * F.col("p_clim")).otherwise(F.col("p_clim"))
        shrink_a = F.when(F.col("n_models") > 0, SHRINK_W * fmean + (1 - SHRINK_W) * F.col("pred_clim_mm")).otherwise(F.col("pred_clim_mm"))
        hp = heads_p(feats, model)
        cols_out = ["station_id", "station_name", "station_lat", "station_lon", "issue_time", "issue_date_sgt",
                    "target_day_sgt", "lead_d", "selection", "model_version", "method", "p_ge_1", "pred_mm",
                    "pred_median_mm", "p_clim", "pred_clim_mm", "confidence", "n_models", "station_active",
                    *[f"fcst_{m}_mm" for m in MODELS], "obs_rain_24h", "obs_rain_72h", "obs_rain_168h",
                    "created_time", "issue_month", *[f"p_ge_{t}" for t in THRESHOLDS]]
        out = (x.withColumn("n_models", n_models.cast("int"))
               .withColumn("_logit", logit).withColumn("_pl", pl)
               .withColumn("model_version", F.when(use_cal, F.lit(mv)).otherwise(F.lit(SHRINK_VERSION)))
               .withColumn("method", F.when(use_cal, F.lit(model["method"])).otherwise(F.lit("raw-clim-shrink")))
               .withColumn("p_ge_1", F.when(use_cal, 1.0 / (1.0 + F.exp(-F.col("_logit")))).otherwise(shrink_p))
               .withColumn("pred_mm", F.when(use_cal, F.greatest(F.exp("_pl") * F.lit(model["smear"]) - 1.0, F.lit(0.0)))
                           .otherwise(shrink_a))
               .withColumn("pred_median_mm", F.when(use_cal, F.greatest(F.expm1("_pl"), F.lit(0.0))).otherwise(shrink_a))
               .withColumn("confidence", F.when(use_cal, F.lit("normal")).otherwise(F.lit("low")))
               .withColumn("selection", F.lit(sel)).withColumn("created_time", F.current_timestamp())
               .withColumn("issue_month", F.date_format("issue_date_sgt", "yyyy-MM")))
        for t in THRESHOLDS:
            out = out.withColumn(f"p_ge_{t}", F.when(use_cal, hp[t]))
        out = out.select(*cols_out)
        for m_, _ in (shadows if sel == "parity" else []):   # bản song song: hạn 1–5 (+ hạn 6–7 nếu có `far`)
            v = m_["model_version"]
            xs = with_clim(x0, "target_day_sgt", v).withColumn("n_models", n_models.cast("int")).where(use_cal)
            pl_s = lin(feats, m_["ols_coef"], m_["ols_intercept"], m_)
            hs = heads_p(feats, m_)
            for t in THRESHOLDS:
                xs = xs.withColumn(f"p_ge_{t}", hs[t])
            xs = (xs.withColumn("_pl", pl_s)
                  .withColumn("model_version", F.lit(v)).withColumn("method", F.lit(m_["method"]))
                  .withColumn("p_ge_1", 1.0 / (1.0 + F.exp(-lin(feats, m_["logit_coef"], m_["logit_intercept"], m_))))
                  .withColumn("pred_mm", F.greatest(F.exp("_pl") * F.lit(m_["smear"]) - 1.0, F.lit(0.0)))
                  .withColumn("pred_median_mm", F.greatest(F.expm1("_pl"), F.lit(0.0)))
                  .withColumn("confidence", F.lit("normal"))
                  .withColumn("selection", F.lit(sel)).withColumn("created_time", F.current_timestamp())
                  .withColumn("issue_month", F.date_format("issue_date_sgt", "yyyy-MM")))
            out = out.unionByName(xs.select(*cols_out))
            if "far" in m_:            # hạn 6–7: logistic hạn xa (rainfall.model.train_model fit_far) thay cho shrink cố định
                fm = m_["far"]
                xf = (with_clim(x0, "target_day_sgt", v).withColumn("n_models", n_models.cast("int"))
                      .where((F.col("lead_d") > max(LEADS)) & (F.col("n_models") > 0)))
                pcc = F.least(F.greatest(F.col("p_clim"), F.lit(0.01)), F.lit(0.99))
                ff = ([F.log(pcc / (1 - pcc)), rowmean, frac, F.sin(mo), F.cos(mo)]
                      + [F.log1p(F.coalesce(F.col(f"obs_rain_{h}h"), F.lit(0.0))) for h in (24, 72, 168)] + [miss])
                xf = (xf.withColumn("model_version", F.lit(v)).withColumn("method", F.lit("cal-far"))
                      .withColumn("p_ge_1", 1.0 / (1.0 + F.exp(-lin(ff, fm["logit_coef"], fm["logit_intercept"], fm))))
                      .withColumn("pred_mm", shrink_a).withColumn("pred_median_mm", shrink_a)
                      .withColumn("confidence", F.lit("low"))
                      .withColumn("selection", F.lit(sel)).withColumn("created_time", F.current_timestamp())
                      .withColumn("issue_month", F.date_format("issue_date_sgt", "yyyy-MM")))
                for t in THRESHOLDS:
                    xf = xf.withColumn(f"p_ge_{t}", F.lit(None).cast("double"))
                out = out.unionByName(xf.select(*cols_out))
        before = DeltaTable.forPath(spark, paths["fo"]).history(1).select("version").first()[0]
        (DeltaTable.forPath(spark, paths["fo"]).alias("t")
         .merge(out.alias("s"), "t.station_id = s.station_id AND t.issue_time = s.issue_time AND t.lead_d = s.lead_d "
                                "AND t.model_version = s.model_version AND t.selection = s.selection AND t.issue_month = s.issue_month")
         .whenNotMatchedInsertAll().execute())
        h = DeltaTable.forPath(spark, paths["fo"]).history(1).select("version", "operationMetrics").first()
        n_new = int(h["operationMetrics"].get("numTargetRowsInserted", 0)) if h["version"] != before else 0
        x0.unpersist()
        stats["serve_batches"] += 1
        stats["forecasts_new"] += n_new
        print(f"[serve {batch_id} {sel}] {len(issues)} ngày phát hành bị chạm ({min(issues)} → {max(issues)}), "
              f"{n_new:,} dự báo mới, {time.time() - t0:.1f} s", flush=True)

    # ---------------- Q2: chấm điểm ------------------------------------------------------------------------------
    def score(batch, batch_id: int) -> None:
        t0 = time.time()
        keys = batch.select("station_id", "target_day_sgt").distinct().cache()
        n_keys = keys.count()
        if n_keys == 0:
            keys.unpersist()
            return
        days = [r[0] for r in keys.select("target_day_sgt").distinct().collect()]
        lab = (spark.read.format("delta").load(src["od"])
               .where(F.col("day_sgt").isin(days) & F.col("is_final") & F.col("is_label_valid"))
               .select("station_id", F.col("day_sgt").alias("target_day_sgt"), F.col("rain_mm").alias("obs_mm"))
               .join(keys, ["station_id", "target_day_sgt"]))
        fo = (spark.read.format("delta").load(paths["fo"]).where(F.col("target_day_sgt").isin(days))
              .select("station_id", "target_day_sgt", "lead_d", "issue_date_sgt", "model_version",
                      F.concat("model_version", F.lit("_"), "selection").alias("source"), "p_ge_1", "pred_mm",
                      "pred_median_mm", *[f"p_ge_{t}" for t in THRESHOLDS]))
        raw = (spark.read.format("delta").load(src["fd"])
               .where(F.col("is_complete") & F.col("target_day_sgt").isin(days))
               .join(F.broadcast(cellmap.select("model", "cell_id", "station_id")), ["model", "cell_id"])
               .select("station_id", "target_day_sgt", "lead_d", "issue_date_sgt", F.lit(None).cast("string").alias("model_version"),
                       F.concat(F.lit("raw_"), "model", F.lit("_"), "selection").alias("source"),
                       F.when(F.col("rain_mm") >= 1, 1.0).otherwise(0.0).alias("p_ge_1"),
                       F.col("rain_mm").alias("pred_mm"), F.col("rain_mm").alias("pred_median_mm"),
                       *[F.when(F.col("rain_mm") >= t, 1.0).otherwise(0.0).alias(f"p_ge_{t}") for t in THRESHOLDS]))
        allf = fo.unionByName(raw)
        if has_nea:                    # dự báo NEA (rainfall.streaming.streaming_fcst_nea): P ∈ {0, 1}, không có lượng mưa
            nea = (nea_for(spark.read.format("delta").load(nea_path).where(F.col("target_day_sgt").isin(days)))
                   .select("station_id", "target_day_sgt", "lead_d", "issue_date_sgt",
                           F.lit(None).cast("string").alias("model_version"), F.concat(F.lit("nea_"), "product").alias("source"),
                           "p_ge_1", F.lit(None).cast("double").alias("pred_mm"),
                           F.lit(None).cast("double").alias("pred_median_mm"),
                           *[F.lit(None).cast("double").alias(f"p_ge_{t}") for t in THRESHOLDS]))
            allf = allf.unionByName(nea)
        sc = with_clim(lab.join(allf, ["station_id", "target_day_sgt"]), "target_day_sgt")
        y = F.when(F.col("obs_mm") >= 1, 1.0).otherwise(0.0)
        sc = (sc.withColumn("y_ge_1", y).withColumn("err", F.col("pred_mm") - F.col("obs_mm"))
              .withColumn("abs_err", F.abs(F.col("pred_median_mm") - F.col("obs_mm")))
              .withColumn("brier", F.pow(F.col("p_ge_1") - F.col("y_ge_1"), 2))
              .withColumn("brier_clim", F.pow(F.col("p_clim") - F.col("y_ge_1"), 2))
              .withColumn("scored_time", F.current_timestamp())
              .withColumn("month", F.date_format("target_day_sgt", "yyyy-MM"))
              .drop("pred_clim_mm"))
        for t in THRESHOLDS:
            pc = (F.element_at(F.array(*[F.lit(float(v)) for v in mge[str(t)]]), F.month("target_day_sgt"))
                  if mge and str(t) in mge else F.lit(None).cast("double"))
            has = F.col(f"p_ge_{t}").isNotNull()
            sc = (sc.withColumn(f"y_ge_{t}", F.when(F.col("obs_mm") >= t, 1.0).otherwise(0.0))
                  .withColumn(f"brier_{t}", F.pow(F.col(f"p_ge_{t}") - F.col(f"y_ge_{t}"), 2))
                  .withColumn(f"p_clim_{t}", pc)
                  .withColumn(f"brier_clim_{t}", F.when(has, F.pow(F.col(f"p_clim_{t}") - F.col(f"y_ge_{t}"), 2))))
        # xóa điểm cũ của các khóa bị chạm rồi ghi lại (khóa mất nhãn hợp lệ → không còn điểm)
        (DeltaTable.forPath(spark, paths["sc"]).alias("t")
         .merge(keys.alias("k"), "t.station_id = k.station_id AND t.target_day_sgt = k.target_day_sgt")
         .whenMatchedDelete().execute())
        sc.write.format("delta").mode("append").save(paths["sc"])
        n_sc = spark.read.format("delta").load(paths["sc"]).where(F.col("target_day_sgt").isin(days)).count()

        # skill_rolling: window_end ∈ [min D, max D + 29] (không quá ngày có điểm lớn nhất)
        allsc = spark.read.format("delta").load(paths["sc"])
        dmin, dmax = min(days), max(days)
        last = allsc.agg(F.max("target_day_sgt")).first()[0]
        if last is None or last < dmin:
            keys.unpersist()
            print(f"[score {batch_id}] {n_keys:,} (trạm, ngày) bị chạm, chưa có điểm, {time.time() - t0:.1f} s", flush=True)
            return
        wend = min(last, dmax + timedelta(days=ROLL_DAYS - 1))
        ends = spark.sql(f"SELECT explode(sequence(DATE '{dmin}', DATE '{wend}')) AS window_end")
        w = (allsc.join(F.broadcast(ends), (allsc.target_day_sgt <= F.col("window_end"))
                        & (allsc.target_day_sgt > F.date_sub("window_end", ROLL_DAYS)))
             .select("window_end", "source", "lead_d", "p_ge_1", "y_ge_1", "brier", "brier_clim", "abs_err",
                     *[f"{c}_{t}" for t in THRESHOLDS for c in ("p_ge", "y_ge", "brier", "brier_clim")]))
        g = ["window_end", "source", "lead_d"]
        agg = w.groupBy(*g).agg(F.count("*").alias("n"), F.sum("y_ge_1").cast("long").alias("n_pos"),
                                F.avg("brier").alias("brier"), F.avg("brier_clim").alias("brier_clim"),
                                F.avg("abs_err").alias("mae"),
                                *[e for t in THRESHOLDS for e in (
                                    F.sum(F.when(F.col(f"p_ge_{t}").isNotNull(), F.col(f"y_ge_{t}"))).cast("long")
                                    .alias(f"n_pos_{t}"),
                                    F.avg(f"brier_{t}").alias(f"brier_{t}"), F.avg(f"brier_clim_{t}").alias(f"brier_clim_{t}"))])
        ties = (w.groupBy(*g, "p_ge_1").agg(F.count("*").alias("cnt"), F.sum("y_ge_1").alias("pos"))
                .withColumn("cum", F.sum("cnt").over(Window.partitionBy(*g).orderBy("p_ge_1")
                                                       .rowsBetween(Window.unboundedPreceding, Window.currentRow)))
                .withColumn("avg_rank", F.col("cum") - F.col("cnt") + (F.col("cnt") + 1) / 2.0)
                .groupBy(*g).agg(F.sum(F.col("pos") * F.col("avg_rank")).alias("rank_pos")))
        sk = (agg.join(ties, g)
              .withColumn("n_neg", F.col("n") - F.col("n_pos"))
              .withColumn("auc", F.when((F.col("n_pos") > 0) & (F.col("n_neg") > 0),
                                        (F.col("rank_pos") - F.col("n_pos") * (F.col("n_pos") + 1) / 2.0)
                                        / (F.col("n_pos") * F.col("n_neg"))))
              .withColumn("bss", F.when(F.col("brier_clim") > 0, 1 - F.col("brier") / F.col("brier_clim")))
              .select("*", *[F.when(F.col(f"brier_clim_{t}") > 0, 1 - F.col(f"brier_{t}") / F.col(f"brier_clim_{t}"))
                             .alias(f"bss_{t}") for t in THRESHOLDS])
              .withColumn("window_days", F.lit(ROLL_DAYS)).withColumn("updated_time", F.current_timestamp())
              .withColumn("month", F.date_format("window_end", "yyyy-MM"))
              .select("window_end", "window_days", "source", "lead_d", "n", "n_pos", "brier", "brier_clim", "bss", "auc",
                      "mae", "updated_time", "month",
                      *[f"{c}_{t}" for t in THRESHOLDS for c in ("n_pos", "brier", "brier_clim", "bss")]))
        (DeltaTable.forPath(spark, paths["sk"]).alias("t")
         .merge(sk.alias("s"), "t.window_end = s.window_end AND t.window_days = s.window_days AND t.source = s.source "
                               "AND t.lead_d = s.lead_d AND t.month = s.month")
         .whenMatchedUpdateAll().whenNotMatchedInsertAll().execute())
        keys.unpersist()
        stats["score_batches"] += 1
        stats["score_keys"] += n_keys
        print(f"[score {batch_id}] {n_keys:,} (trạm, ngày) bị chạm, {n_sc:,} điểm trên {len(days)} ngày, "
              f"skill_rolling {dmin} → {wend}, {time.time() - t0:.1f} s", flush=True)

    def stream_cdf(path):
        return (spark.readStream.format("delta").option("readChangeFeed", "true").option("startingVersion", 0).load(path)
                .where(F.col("_change_type") != "update_preimage"))

    def start(df, fn, name):
        w = df.writeStream.foreachBatch(fn).option("checkpointLocation", ck[name]).queryName(name)
        w = w.trigger(availableNow=True) if args.trigger == "available-now" else w.trigger(processingTime=args.trigger)
        return w.start()

    q_serve_src = stream_cdf(src["fd"]).select("issue_date_sgt", "selection")
    q_score_src = (stream_cdf(src["od"]).select("station_id", F.col("day_sgt").alias("target_day_sgt"))
                   .unionByName(stream_cdf(paths["fo"]).select("station_id", "target_day_sgt")))
    print(f"mô hình {mv}; song song: {[m_['model_version'] for m_, _ in shadows] or 'không'}; "
          f"hạn 6–7 / không có mô hình: {SHRINK_VERSION} (w = {SHRINK_W})", flush=True)
    if args.serve_from:            # áp lại các ngày phát hành cũ (vd. bản song song mới thêm); MERGE chỉ thêm hàng thiếu
        serve(spark.read.format("delta").load(src["fd"])
              .where(F.col("issue_date_sgt") >= F.lit(args.serve_from).cast("date"))
              .select("issue_date_sgt", "selection"), -1)
    # dự báo NEA mới/sửa (kể cả backfill cho ngày đã có nhãn) → chấm lại (trạm, ngày mục tiêu); query riêng, checkpoint riêng
    q_nea_src = (nea_for(stream_cdf(nea_path).select("target_day_sgt", "region")).select("station_id", "target_day_sgt")
                 if has_nea else None)
    if args.trigger == "available-now":
        start(q_serve_src, serve, "serve").awaitTermination()
        start(q_score_src, score, "score").awaitTermination()
        if q_nea_src is not None:
            start(q_nea_src, score, "score_nea").awaitTermination()
    else:
        start(q_serve_src, serve, "serve")
        start(q_score_src, score, "score")
        if q_nea_src is not None:
            start(q_nea_src, score, "score_nea")
        spark.streams.awaitAnyTermination()
    cellmap.unpersist()
    print("job kết thúc", flush=True)
    return stats


def main(argv: list[str] | None = None) -> None:
    from rainfall.common.spark_common import spark_session
    run(spark_session("serve_score"), parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
