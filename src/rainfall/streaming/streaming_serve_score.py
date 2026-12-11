"""Spark Structured Streaming: áp mô hình → gold.forecast_out; chấm điểm → gold.scores, gold.skill_rolling.

Theo docs/design/data_flows.md mục 6.3, 6.4, 7 (Q1–Q3). Một SparkSession, hai query (cùng container với giới hạn 2300 MB nên không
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
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

from delta.tables import DeltaTable
from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql import types as T

from rainfall.common.config import SHRINK_VERSION, SHRINK_W, THRESHOLDS
from rainfall.streaming.serve_forecast import make_serve
from rainfall.streaming.serve_model import ModelSet
from rainfall.streaming.serve_scoring import make_score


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
    ms = ModelSet(spark, args.model_dir, args.model_version, args.shadow_versions)
    MODELS, mv, SHADOW_NAMES = ms.MODELS, ms.mv, [m_["model_version"] for m_, _ in ms.shadows]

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

    ctx = SimpleNamespace(spark=spark, src=src, paths=paths, stations=stations, cellmap=cellmap, models=ms, stats=stats,
                          nea_for=nea_for, has_nea=has_nea, nea_path=nea_path)
    serve, score = make_serve(ctx), make_score(ctx)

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
    print(f"mô hình {mv}; song song: {SHADOW_NAMES or 'không'}; "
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
        serve.catch_up()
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
