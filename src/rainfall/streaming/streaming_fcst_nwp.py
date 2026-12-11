"""Spark Structured Streaming: Kafka `fcst.nwp` → Delta bronze → silver.fcst_nwp_hourly → gold.fcst_nwp_daily (parity).

Theo docs/design/data_flows.md mục 2.3–2.7, 6.2 (Q1, Q2, Q5), cùng logic với rainfall.batch.transform_fcst_nwp (DuckDB) để so được:

  readStream(kafka fcst.nwp) → from_json (thời gian lấy từ bản ghi)
    → foreachBatch:
        1. append bronze.fcst_nwp (kèm topic/partition/offset/timestamp Kafka, processed_time), partition model, event_month
        2. khử trùng lặp trong lô rồi MERGE silver.fcst_nwp_hourly ON (model, cell_id, variable, init_time, event_time).
           Bản thắng theo thứ tự (hạng nguồn, previous_day): single_run > meta_json > inferred_previous_day (mục 2.6), rồi
           previous_day nhỏ nhất — giống `row_number() ... ORDER BY previous_day` của batch. Cùng hạng mà giá trị đổi và
           ingest_time không cũ hơn → cập nhật (revision_count + 1). prev_runs_visible = đã từng có bản Previous Runs.
        3. (model, cell_id, target_day_sgt) bị chạm → tính lại từ silver (chỉ precipitation, prev_runs_visible) cho hạn
           d = 1..7: issue_time = 00:00Z ngày D − d; với mỗi giờ V chỉ xét bản ghi có issue_time ≤ issue_time của hàng, lấy
           init_time mới nhất; rain_mm = tổng 24 giờ (NULL nếu thiếu giờ) → MERGE gold.fcst_nwp_daily ON (model, cell_id,
           issue_time, target_day_sgt, selection).

Ngày mục tiêu của giờ V = ngày SGT của (V − interval_s): V ∈ (D 00:00, D+1 00:00] SGT thuộc ngày D (mục 0.1).
Không có dedup stateful theo watermark (xem rainfall.streaming.streaming_obs_rain): MERGE idempotent và tính lại toàn bộ khóa bị
chạm nên replay chạy lại, chạy chồng, hay đến muộn đều cho cùng kết quả.

Hai biến thể (Q2, cột selection): 'parity' chỉ dùng bản ghi prev_runs_visible (giống lịch sử Previous Runs mà mô hình được
huấn luyện); 'latest' dùng MỌI bản ghi silver, kể cả Single Runs live (lần chạy mới nhất có trước giờ phát hành) — chỉ để
so sánh kỹ năng. Bản ghi live có từ 2026-10-24 (bronze fcst_nwp_live; replay: replay_to_kafka.py --source fcst-live).
--recompute-from D: trước khi đọc Kafka, tính lại gold cho mọi (mô hình, ô, ngày mục tiêu ≥ D) đang có trong silver.

  spark-submit ... streaming_fcst_nwp.py [--trigger available-now|10 seconds] [--starting-offsets earliest] [--reset]
"""
import argparse
import shutil
import sys
import time
from pathlib import Path

from delta.tables import DeltaTable
from pyspark.sql import SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql import types as T

MAX_LEAD_D = 7
from rainfall.common.config import SGT_ZONE as SGT

PREV_RUNS = "open_meteo_previous_runs"

MSG_SCHEMA = T.StructType([
    T.StructField("schema_version", T.IntegerType()), T.StructField("source", T.StringType()),
    T.StructField("model", T.StringType()), T.StructField("cell_lat", T.DoubleType()),
    T.StructField("cell_lon", T.DoubleType()), T.StructField("cell_id", T.StringType()),
    T.StructField("variable", T.StringType()), T.StructField("unit", T.StringType()),
    T.StructField("event_time", T.StringType()), T.StructField("interval_s", T.IntegerType()),
    T.StructField("value", T.DoubleType()), T.StructField("init_time", T.StringType()),
    T.StructField("init_time_method", T.StringType()), T.StructField("previous_day", T.IntegerType()),
    T.StructField("lead_h", T.IntegerType()), T.StructField("issue_time", T.StringType()),
    T.StructField("issue_time_method", T.StringType()), T.StructField("ingest_time", T.StringType()),
    T.StructField("producer_mode", T.StringType()), T.StructField("fetch_id", T.StringType()),
])
# hạng nguồn (nhỏ thắng), mục 2.6
SOURCE_RANK = ("CASE init_time_method WHEN 'single_run' THEN 0 WHEN 'meta_json' THEN 1 "
                     "WHEN 'inferred_previous_day' THEN 2 ELSE 3 END")


def create_tables(spark, base: Path) -> dict[str, str]:
    p = {"bronze": f"{base}/bronze/fcst_nwp", "silver": f"{base}/silver/fcst_nwp_hourly",
         "gold": f"{base}/gold/fcst_nwp_daily"}
    ts, st, dt, i, d, b, lg = (T.TimestampType(), T.StringType(), T.DateType(), T.IntegerType(), T.DoubleType(),
                               T.BooleanType(), T.LongType())

    def create(path, cols, part, cdf=False):
        t = DeltaTable.createIfNotExists(spark).location(path)
        for name, typ in cols:
            t = t.addColumn(name, typ)
        if cdf:
            t = t.property("delta.enableChangeDataFeed", "true")
        t.partitionedBy(*part).execute()

    msg_cols = [(f.name, {T.StringType(): st, T.IntegerType(): i, T.DoubleType(): d}[f.dataType]) for f in MSG_SCHEMA]
    msg_cols = [(n, ts if n in ("event_time", "init_time", "issue_time", "ingest_time") else t) for n, t in msg_cols]
    create(p["bronze"], msg_cols + [("kafka_topic", st), ("kafka_partition", i), ("kafka_offset", lg),
                                    ("kafka_timestamp", ts), ("processed_time", ts), ("event_month", st)],
           ["model", "event_month"])
    create(p["silver"], [("model", st), ("cell_id", st), ("cell_lat", d), ("cell_lon", d), ("variable", st), ("unit", st),
                         ("event_time", ts), ("interval_s", i), ("value", d), ("init_time", ts), ("issue_time", ts),
                         ("previous_day", i), ("lead_h", i), ("source", st), ("init_time_method", st),
                         ("source_rank", i), ("prev_runs_visible", b), ("target_day_sgt", dt),
                         ("first_ingest_time", ts), ("last_ingest_time", ts), ("revision_count", i),
                         ("event_month", st)], ["model", "event_month"])
    create(p["gold"], [("model", st), ("cell_id", st), ("issue_time", ts), ("issue_date_sgt", dt), ("lead_d", i),
                       ("target_day_sgt", dt), ("selection", st), ("rain_mm", d), ("n_hours", lg), ("is_complete", b),
                       ("min_init_time", ts), ("max_init_time", ts), ("max_issue_time", ts), ("n_inits", lg),
                       ("revision_count", i), ("last_update_time", ts), ("issue_month", st)], ["model", "issue_month"],
           cdf=True)   # CDF: job áp mô hình (streaming_serve_score.py) đọc các lần phát hành mới/đổi
    return p


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bootstrap", default="kafka:19092")
    ap.add_argument("--topic", default="fcst.nwp")
    ap.add_argument("--delta-dir", default="/data/delta")
    ap.add_argument("--checkpoint", default="/data/delta/_checkpoints/fcst_nwp")
    ap.add_argument("--starting-offsets", default="earliest")
    ap.add_argument("--max-offsets-per-trigger", type=int, default=100000)
    ap.add_argument("--trigger", default="10 seconds", help="'available-now' (xử lý hết rồi thoát) hoặc chu kỳ, vd '10 seconds'")
    ap.add_argument("--reset", action="store_true", help="xóa checkpoint và ba bảng Delta trước khi chạy")
    ap.add_argument("--recompute-from", help="tính lại gold (cả hai selection) cho ngày mục tiêu ≥ ngày này từ silver")
    return ap.parse_args(argv)


def run(spark: SparkSession, args: argparse.Namespace) -> dict:
    """Chạy query tới khi xong (available-now) hoặc mãi (chu kỳ). Trả về thống kê để streaming_cycle.py ghi log."""
    base = Path(args.delta_dir)
    if args.reset:
        for sub in ("bronze/fcst_nwp", "silver/fcst_nwp_hourly", "gold/fcst_nwp_daily"):
            shutil.rmtree(base / sub, ignore_errors=True)
        shutil.rmtree(args.checkpoint, ignore_errors=True)
    paths = create_tables(spark, base)
    stats = {"batches": 0, "records": 0, "gold_keys": 0}

    raw = (spark.readStream.format("kafka").option("kafka.bootstrap.servers", args.bootstrap)
           .option("subscribe", args.topic).option("startingOffsets", args.starting_offsets)
           .option("maxOffsetsPerTrigger", args.max_offsets_per_trigger).option("failOnDataLoss", "false").load())
    parsed = (raw.select(F.from_json(F.col("value").cast("string"), MSG_SCHEMA).alias("r"),
                         F.col("topic").alias("kafka_topic"), F.col("partition").alias("kafka_partition"),
                         F.col("offset").alias("kafka_offset"), F.col("timestamp").alias("kafka_timestamp"))
              .select("r.*", "kafka_topic", "kafka_partition", "kafka_offset", "kafka_timestamp"))
    for c in ("event_time", "init_time", "issue_time", "ingest_time"):
        parsed = parsed.withColumn(c, F.col(c).cast("timestamp"))   # chuỗi ISO có offset → UTC
    parsed = (parsed.where(F.col("cell_id").isNotNull() & F.col("event_time").isNotNull() & F.col("init_time").isNotNull()
                           & F.col("variable").isNotNull())
              .withColumn("interval_s", F.coalesce("interval_s", F.lit(3600))))

    leads = spark.range(1, MAX_LEAD_D + 1).select(F.col("id").cast("int").alias("lead_d"))

    def recompute_gold(touched) -> None:
        """Tính lại gold.fcst_nwp_daily (parity và latest) cho các (model, cell_id, target_day_sgt) trong `touched`."""
        # giờ của ngày D nằm trong event_month của D hoặc của D − 1 ngày (00:00–08:00 SGT = 16Z hôm trước)
        months = sorted({m for r in touched.select(
            F.date_format("target_day_sgt", "yyyy-MM"), F.date_format(F.date_sub("target_day_sgt", 1), "yyyy-MM")
        ).distinct().collect() for m in r})
        models = [r[0] for r in touched.select("model").distinct().collect()]
        sil_all = (spark.read.format("delta").load(paths["silver"])
                   .where(F.col("model").isin(models) & F.col("event_month").isin(months)
                          & (F.col("variable") == "precipitation"))
                   .join(F.broadcast(touched), ["model", "cell_id", "target_day_sgt"]))
        golds = []
        for selection, sil in (("parity", sil_all.where(F.col("prev_runs_visible"))), ("latest", sil_all)):
            cand = (sil.crossJoin(F.broadcast(leads))
                    .withColumn("issue_date_sgt", F.expr("date_sub(target_day_sgt, lead_d)"))
                    .withColumn("issue_ts", F.to_timestamp("issue_date_sgt"))          # 00:00Z = 08:00 SGT
                    .where(F.col("issue_time") <= F.col("issue_ts")))
            pick = (cand.withColumn("_rn", F.row_number().over(
                        Window.partitionBy("model", "cell_id", "event_time", "lead_d").orderBy(F.col("init_time").desc())))
                    .where("_rn = 1"))
            golds.append(pick.groupBy("model", "cell_id", "issue_ts", "issue_date_sgt", "lead_d", "target_day_sgt")
                         .agg(F.count("*").alias("n_hours"), F.sum("value").alias("_sum"),
                              F.min("init_time").alias("min_init_time"), F.max("init_time").alias("max_init_time"),
                              F.max("issue_time").alias("max_issue_time"), F.countDistinct("init_time").alias("n_inits"))
                         .select("model", "cell_id", F.col("issue_ts").alias("issue_time"), "issue_date_sgt", "lead_d",
                                 "target_day_sgt", F.lit(selection).alias("selection"),
                                 F.when(F.col("n_hours") == 24, F.round("_sum", 3)).alias("rain_mm"), "n_hours",
                                 (F.col("n_hours") == 24).alias("is_complete"), "min_init_time", "max_init_time",
                                 "max_issue_time", "n_inits", F.lit(0).alias("revision_count"),
                                 F.current_timestamp().alias("last_update_time"),
                                 F.date_format("issue_date_sgt", "yyyy-MM").alias("issue_month")))
        gold = golds[0].unionByName(golds[1])
        gkey = ["model", "cell_id", "issue_time", "target_day_sgt", "selection", "issue_month"]
        (DeltaTable.forPath(spark, paths["gold"]).alias("t")
         .merge(gold.alias("s"), " AND ".join(f"t.{c} = s.{c}" for c in gkey))
         .whenMatchedUpdate(condition="NOT (t.rain_mm <=> s.rain_mm) OR t.n_hours <> s.n_hours "
                                      "OR NOT (t.max_init_time <=> s.max_init_time) OR t.n_inits <> s.n_inits",
                            set={**{c: f"s.{c}" for c in ("rain_mm", "n_hours", "is_complete", "min_init_time",
                                                          "max_init_time", "max_issue_time", "n_inits",
                                                          "last_update_time")},
                                 "revision_count": "t.revision_count + CASE WHEN NOT (t.rain_mm <=> s.rain_mm) "
                                                   "OR t.n_hours <> s.n_hours THEN 1 ELSE 0 END"})
         .whenNotMatchedInsertAll().execute())

    if args.recompute_from:
        t0 = time.time()
        touched = (spark.read.format("delta").load(paths["silver"])
                   .where((F.col("variable") == "precipitation")
                          & (F.col("target_day_sgt") >= F.lit(args.recompute_from).cast("date")))
                   .select("model", "cell_id", "target_day_sgt").distinct().cache())
        n = touched.count()
        recompute_gold(touched)
        touched.unpersist()
        print(f"[recompute] {n:,} (mô hình, ô, ngày mục tiêu) ≥ {args.recompute_from}, {time.time() - t0:.1f} s", flush=True)

    def process(batch, batch_id: int) -> None:
        t0 = time.time()
        batch = batch.persist()
        n_in = batch.count()
        if n_in == 0:
            batch.unpersist()
            return
        # 1. bronze
        (batch.withColumn("event_month", F.date_format("event_time", "yyyy-MM"))
         .withColumn("processed_time", F.current_timestamp())
         .write.format("delta").mode("append").option("mergeSchema", "true").save(paths["bronze"]))
        # 2. silver: một dòng cho mỗi khóa trong lô — hạng nguồn, previous_day nhỏ nhất, rồi ingest_time mới nhất
        key = ["model", "cell_id", "variable", "init_time", "event_time"]
        ranked = (batch.withColumn("source_rank", F.expr(SOURCE_RANK))
                  .withColumn("_pd", F.coalesce("previous_day", F.lit(-1)))
                  .withColumn("_rn", F.row_number().over(Window.partitionBy(*key).orderBy(
                      "source_rank", "_pd", F.col("ingest_time").desc(), F.col("kafka_offset").desc())))
                  .withColumn("_any_prev", F.max((F.col("source") == PREV_RUNS).cast("int")).over(Window.partitionBy(*key)) == 1))
        s = (ranked.where("_rn = 1")
             .select(*key, "cell_lat", "cell_lon", "unit", "interval_s", "value", "issue_time", "previous_day", "lead_h",
                     "source", "init_time_method", "source_rank", F.col("_any_prev").alias("prev_runs_visible"),
                     F.col("ingest_time").alias("first_ingest_time"), F.col("ingest_time").alias("last_ingest_time"))
             .withColumn("revision_count", F.lit(0))
             .withColumn("target_day_sgt", F.to_date(F.from_utc_timestamp(
                 F.timestamp_seconds(F.unix_seconds("event_time") - F.col("interval_s")), SGT)))
             .withColumn("event_month", F.date_format("event_time", "yyyy-MM")).persist())
        better = ("s.source_rank < t.source_rank OR (s.source_rank = t.source_rank AND "
                  "coalesce(s.previous_day, -1) < coalesce(t.previous_day, -1))")
        same = "s.source_rank = t.source_rank AND coalesce(s.previous_day, -1) = coalesce(t.previous_day, -1)"
        upd = {c: f"s.{c}" for c in ("cell_lat", "cell_lon", "unit", "interval_s", "value", "issue_time", "previous_day",
                                     "lead_h", "source", "init_time_method", "source_rank", "last_ingest_time")}
        upd["prev_runs_visible"] = "t.prev_runs_visible OR s.prev_runs_visible"
        upd["revision_count"] = "t.revision_count + CASE WHEN t.value <=> s.value THEN 0 ELSE 1 END"
        (DeltaTable.forPath(spark, paths["silver"]).alias("t")
         .merge(s.alias("s"), " AND ".join(f"t.{c} = s.{c}" for c in key + ["event_month"]))
         .whenMatchedUpdate(condition=better, set=upd)
         .whenMatchedUpdate(condition=f"{same} AND NOT (t.value <=> s.value) AND s.last_ingest_time >= t.last_ingest_time",
                            set=upd)
         .whenMatchedUpdate(condition="s.prev_runs_visible AND NOT t.prev_runs_visible", set={"prev_runs_visible": "true"})
         .whenNotMatchedInsertAll().execute())
        # 3. gold: tính lại (model, cell_id, target_day_sgt) bị chạm
        touched = s.where(F.col("variable") == "precipitation").select("model", "cell_id", "target_day_sgt").distinct()
        if touched.isEmpty():
            n_s, n_g = s.count(), 0
        else:
            recompute_gold(touched)
            n_s, n_g = s.count(), touched.count()
        s.unpersist()
        batch.unpersist()
        stats["batches"] += 1
        stats["records"] += n_in
        stats["gold_keys"] += n_g
        print(f"[batch {batch_id}] {n_in:,} bản ghi → silver {n_s:,} khóa, {n_g:,} (mô hình, ô, ngày mục tiêu) tính lại, "
              f"{time.time() - t0:.1f} s", flush=True)

    writer = parsed.writeStream.foreachBatch(process).option("checkpointLocation", args.checkpoint)
    if args.trigger == "available-now":
        writer = writer.trigger(availableNow=True)
    else:
        writer = writer.trigger(processingTime=args.trigger)
    q = writer.start()
    q.awaitTermination()
    print("job kết thúc", flush=True)
    return stats


def main(argv: list[str] | None = None) -> None:
    from rainfall.common.spark_common import spark_session
    run(spark_session("fcst_nwp_streaming"), parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
