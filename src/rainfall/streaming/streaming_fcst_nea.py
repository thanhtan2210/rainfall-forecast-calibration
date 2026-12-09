"""Spark Structured Streaming: Kafka `fcst.nea` (dự báo NEA 24 giờ / 4 ngày, rainfall.ingest.collect_nea_forecast)
→ Delta bronze/fcst_nea → silver/fcst_nea → gold/fcst_nea_daily (bước `nea` của rainfall.streaming.streaming_cycle).

  1. bronze: append (kèm metadata Kafka), partition issue_month
  2. silver: một dòng cho mỗi (product, issue_time, target_day_sgt, region); bản có updated_time/ingest_time mới hơn thắng
  3. gold (Change Data Feed, nguồn chấm điểm của rainfall.streaming.streaming_serve_score): với mỗi (product, ngày phát hành I SGT)
     bị chạm — lấy lần phát hành MUỘN NHẤT trong ngày I có giờ phát hành < mốc (4d: 08:00 SGT = mốc phát hành của
     cal-v1; 24h: 18:00 SGT, tức bản ~17:30 cho ngày mai — NEA có thêm ~10 giờ thông tin so với mô hình); giữ các ngày mục
     tiêu D > I được phủ ≥ 12 giờ; lead_d = D − I; p_ge_1 = 1 nếu có khoảng báo mưa, ngược lại 0 (NEA không công bố xác suất).
     Thay toàn bộ dòng của (product, I) bị chạm (xóa rồi ghi).
Mốc dùng `issue_time` (timestamp của bản ghi), không dùng updatedTimestamp: dữ liệu cũ đặt updatedTimestamp chung cho cả ngày.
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

from rainfall.common.config import NEA_CUTOFF_H as CUTOFF_H
from rainfall.common.config import SGT_ZONE as SGT

MIN_HOURS = 12.0

MSG_SCHEMA = T.StructType([T.StructField(n, t) for n, t in [
    ("schema_version", T.IntegerType()), ("source", T.StringType()), ("product", T.StringType()),
    ("issue_time", T.StringType()), ("updated_time", T.StringType()), ("ingest_time", T.StringType()),
    ("producer_mode", T.StringType()), ("fetch_id", T.StringType()), ("target_day_sgt", T.StringType()),
    ("region", T.StringType()), ("codes", T.ArrayType(T.StringType())), ("texts", T.ArrayType(T.StringType())),
    ("hours", T.DoubleType()), ("rain", T.BooleanType()), ("general_code", T.StringType()),
    ("t_high", T.DoubleType()), ("t_low", T.DoubleType()), ("rh_high", T.DoubleType()), ("rh_low", T.DoubleType()),
    ("wind_dir", T.StringType()), ("wind_low_kmh", T.DoubleType()), ("wind_high_kmh", T.DoubleType())]])
FIELDS = ["product", "issue_time", "updated_time", "ingest_time", "target_day_sgt", "region", "codes", "texts", "hours",
          "rain", "general_code", "t_high", "t_low", "rh_high", "rh_low", "wind_dir", "wind_low_kmh", "wind_high_kmh"]
GOLD_COLS = ["product", "issue_date_sgt", "issue_time", "target_day_sgt", "lead_d", "region", "p_ge_1", "codes", "hours",
             "t_high", "t_low", "wind_dir", "selected_time", "month"]


def paths_of(base) -> dict:
    return {"bronze": f"{base}/bronze/fcst_nea", "silver": f"{base}/silver/fcst_nea", "gold": f"{base}/gold/fcst_nea_daily"}


def create_tables(spark, base) -> dict:
    p = paths_of(base)
    ts, st, dt, d, i = T.TimestampType(), T.StringType(), T.DateType(), T.DoubleType(), T.IntegerType()
    arr = T.ArrayType(T.StringType())
    core = [("product", st), ("issue_time", ts), ("updated_time", ts), ("ingest_time", ts), ("target_day_sgt", dt),
            ("region", st), ("codes", arr), ("texts", arr), ("hours", d), ("rain", T.BooleanType()), ("general_code", st),
            ("t_high", d), ("t_low", d), ("rh_high", d), ("rh_low", d), ("wind_dir", st), ("wind_low_kmh", d),
            ("wind_high_kmh", d)]

    def create(path, cols, part, cdf=False):
        t = DeltaTable.createIfNotExists(spark).location(path)
        for name, typ in cols:
            t = t.addColumn(name, typ)
        if cdf:
            t = t.property("delta.enableChangeDataFeed", "true")
        t.partitionedBy(part).execute()

    create(p["bronze"], core + [("producer_mode", st), ("fetch_id", st), ("kafka_partition", i), ("kafka_offset", T.LongType()),
                                ("kafka_timestamp", ts), ("processed_time", ts), ("issue_month", st)], "issue_month")
    create(p["silver"], core + [("issue_date_sgt", dt), ("issue_month", st)], "issue_month")
    create(p["gold"], [("product", st), ("issue_date_sgt", dt), ("issue_time", ts), ("target_day_sgt", dt), ("lead_d", i),
                       ("region", st), ("p_ge_1", d), ("codes", st), ("hours", d), ("t_high", d), ("t_low", d),
                       ("wind_dir", st), ("selected_time", ts), ("month", st)], "month", cdf=True)
    return p


def select_issues(silver):
    """silver (các (product, I) cần tính) → dòng gold theo quy tắc mốc giờ phát hành."""
    local_h = F.hour(F.from_utc_timestamp("issue_time", SGT))
    cut = F.when(F.col("product") == "4d", CUTOFF_H["4d"]).otherwise(CUTOFF_H["24h"])
    elig = silver.where((local_h < cut) & (F.col("target_day_sgt") > F.col("issue_date_sgt")))
    last = elig.withColumn("_last", F.max("issue_time").over(Window.partitionBy("product", "issue_date_sgt")))
    return (last.where((F.col("issue_time") == F.col("_last")) & (F.col("hours") >= MIN_HOURS))
            .withColumn("lead_d", F.datediff("target_day_sgt", "issue_date_sgt"))
            .withColumn("p_ge_1", F.when(F.col("rain"), 1.0).otherwise(0.0))
            .withColumn("codes", F.concat_ws(",", "codes"))
            .withColumn("selected_time", F.current_timestamp())
            .withColumn("month", F.date_format("target_day_sgt", "yyyy-MM"))
            .select(*GOLD_COLS))


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bootstrap", default="kafka:19092")
    ap.add_argument("--topic", default="fcst.nea")
    ap.add_argument("--delta-dir", default="/data/delta")
    ap.add_argument("--checkpoint", default="/data/delta/_checkpoints/fcst_nea")
    ap.add_argument("--trigger", default="available-now")
    ap.add_argument("--reset", action="store_true")
    return ap.parse_args(argv)


def run(spark: SparkSession, args) -> dict:
    base = Path(args.delta_dir)
    if args.reset:
        for sub in ("bronze/fcst_nea", "silver/fcst_nea", "gold/fcst_nea_daily"):
            shutil.rmtree(base / sub, ignore_errors=True)
        shutil.rmtree(args.checkpoint, ignore_errors=True)
    p = create_tables(spark, base)
    stats = {"batches": 0, "records": 0, "gold_rows": 0}
    raw = (spark.readStream.format("kafka").option("kafka.bootstrap.servers", args.bootstrap)
           .option("subscribe", args.topic).option("startingOffsets", "earliest").option("failOnDataLoss", "false").load())
    parsed = (raw.select(F.from_json(F.col("value").cast("string"), MSG_SCHEMA).alias("r"),
                         F.col("partition").alias("kafka_partition"), F.col("offset").alias("kafka_offset"),
                         F.col("timestamp").alias("kafka_timestamp"))
              .select("r.*", "kafka_partition", "kafka_offset", "kafka_timestamp")
              .where(F.col("product").isNotNull() & F.col("issue_time").isNotNull())
              .withColumn("issue_time", F.col("issue_time").cast("timestamp"))
              .withColumn("updated_time", F.col("updated_time").cast("timestamp"))
              .withColumn("ingest_time", F.col("ingest_time").cast("timestamp"))
              .withColumn("target_day_sgt", F.col("target_day_sgt").cast("date"))
              .withColumn("issue_date_sgt", F.to_date(F.from_utc_timestamp("issue_time", SGT)))
              .withColumn("issue_month", F.date_format("issue_date_sgt", "yyyy-MM")))

    def process(batch, batch_id):
        t0 = time.time()
        batch = batch.persist()
        n_in = batch.count()
        if n_in == 0:
            batch.unpersist()
            return
        (batch.withColumn("processed_time", F.current_timestamp())
         .select(*FIELDS, "producer_mode", "fetch_id", "kafka_partition", "kafka_offset", "kafka_timestamp",
                 "processed_time", "issue_month")
         .write.format("delta").mode("append").save(p["bronze"]))
        w = Window.partitionBy("product", "issue_time", "target_day_sgt", "region").orderBy(
            F.col("updated_time").desc(), F.col("ingest_time").desc())
        s = (batch.withColumn("_rn", F.row_number().over(w)).where("_rn = 1")
             .select(*FIELDS, "issue_date_sgt", "issue_month"))
        (DeltaTable.forPath(spark, p["silver"]).alias("t")
         .merge(s.alias("s"), "t.product = s.product AND t.issue_time = s.issue_time AND t.target_day_sgt = s.target_day_sgt "
                              "AND t.region = s.region AND t.issue_month = s.issue_month")
         .whenMatchedUpdateAll(condition="s.updated_time > t.updated_time OR (s.updated_time = t.updated_time "
                                         "AND s.ingest_time > t.ingest_time)")
         .whenNotMatchedInsertAll().execute())
        touched = [(r[0], r[1]) for r in s.select("product", "issue_date_sgt").distinct().collect()]
        tk = spark.createDataFrame(touched, "product string, issue_date_sgt date")
        months = sorted({d.strftime("%Y-%m") for _, d in touched})
        silver = (spark.read.format("delta").load(p["silver"]).where(F.col("issue_month").isin(months))
                  .join(F.broadcast(tk), ["product", "issue_date_sgt"]))
        gold = select_issues(silver).persist()
        gd = DeltaTable.forPath(spark, p["gold"])
        gd.alias("t").merge(F.broadcast(tk).alias("k"), "t.product = k.product AND t.issue_date_sgt = k.issue_date_sgt") \
            .whenMatchedDelete().execute()
        gold.write.format("delta").mode("append").save(p["gold"])
        n_g = gold.count()
        gold.unpersist()
        batch.unpersist()
        stats["batches"] += 1
        stats["records"] += n_in
        stats["gold_rows"] += n_g
        print(f"[nea batch {batch_id}] {n_in:,} bản ghi, {len(touched)} (sản phẩm, ngày phát hành) → gold {n_g:,} dòng, "
              f"{time.time() - t0:.1f} s", flush=True)

    writer = parsed.writeStream.foreachBatch(process).option("checkpointLocation", args.checkpoint)
    writer = writer.trigger(availableNow=True) if args.trigger == "available-now" else writer.trigger(processingTime=args.trigger)
    writer.start().awaitTermination()
    return stats


def main(argv=None):
    from rainfall.common.spark_common import spark_session
    run(spark_session("fcst_nea_streaming"), parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
