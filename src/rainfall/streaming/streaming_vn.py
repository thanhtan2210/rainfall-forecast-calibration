"""Spark Structured Streaming: Kafka `obs.synop.vn` (bản tin SYNOP Việt Nam, rainfall.vn.ingest_ogimet --kafka)
→ Delta vn/bronze/synop → vn/silver/synop → vn/gold/obs_rain_daily (bước `vn` của rainfall.streaming.streaming_cycle).

  1. bronze: append (kèm metadata Kafka), partition month
  2. silver: một dòng cho mỗi (wmo, time); bản có ingest_time mới hơn thắng (Ogimet có bản sửa, bản báo muộn)
  3. gold: mưa 24 giờ báo lúc 12Z = ngày mưa D (19:00 hôm trước → 19:00 ngày D giờ Việt Nam); MERGE theo (wmo, day).
     Thiếu nhóm mưa → không có dòng (không phải 0 mm).
Gửi lại cùng bản tin nhiều lần không tạo dòng trùng ở silver và gold.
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

REPORT_HOUR_UTC = 12          # = rainfall.vn.config.REPORT_HOUR_UTC (không import để job Spark không cần pyarrow)
NUM = ["rain_24h", "temp", "dewpoint", "rh", "slp", "wind_speed", "wind_dir", "cloud_okta"]
MSG_SCHEMA = T.StructType([T.StructField("schema_version", T.IntegerType()), T.StructField("source", T.StringType()),
                           T.StructField("wmo", T.StringType()), T.StructField("time", T.StringType()),
                           T.StructField("trace", T.BooleanType()), T.StructField("ingest_time", T.StringType()),
                           *[T.StructField(c, T.DoubleType()) for c in NUM]])
FIELDS = ["wmo", "time", "rain_24h", "trace", "temp", "dewpoint", "rh", "slp", "wind_speed", "wind_dir", "cloud_okta",
          "ingest_time", "source"]


def paths_of(base) -> dict:
    return {"bronze": f"{base}/vn/bronze/synop", "silver": f"{base}/vn/silver/synop",
            "gold": f"{base}/vn/gold/obs_rain_daily"}


def create_tables(spark, base) -> dict:
    p = paths_of(base)
    ts, st, d = T.TimestampType(), T.StringType(), T.DoubleType()
    core = [("wmo", st), ("time", ts), ("rain_24h", d), ("trace", T.BooleanType()),
            *[(c, d) for c in NUM[1:]], ("ingest_time", ts), ("source", st)]

    def create(path, cols, part):
        t = DeltaTable.createIfNotExists(spark).location(path)
        for name, typ in cols:
            t = t.addColumn(name, typ)
        t.partitionedBy(part).execute()

    create(p["bronze"], core + [("kafka_partition", T.IntegerType()), ("kafka_offset", T.LongType()),
                                ("kafka_timestamp", ts), ("processed_time", ts), ("month", st)], "month")
    create(p["silver"], core + [("month", st)], "month")
    create(p["gold"], [("wmo", st), ("day", T.DateType()), ("rain_mm", d), ("trace", T.BooleanType()),
                       ("ingest_time", ts), ("month", st)], "month")
    return p


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bootstrap", default="kafka:19092")
    ap.add_argument("--topic", default="obs.synop.vn")
    ap.add_argument("--delta-dir", default="/data/delta")
    ap.add_argument("--checkpoint", default="/data/delta/_checkpoints/vn_synop")
    ap.add_argument("--trigger", default="available-now")
    ap.add_argument("--reset", action="store_true")
    return ap.parse_args(argv)


def latest(df):
    """Một dòng cho mỗi (wmo, time): ingest_time mới nhất."""
    w = Window.partitionBy("wmo", "time").orderBy(F.col("ingest_time").desc())
    return df.withColumn("_rn", F.row_number().over(w)).where("_rn = 1").drop("_rn")


def daily(silver):
    """silver → dòng gold: bản tin 12Z có nhóm mưa."""
    return (silver.where((F.hour("time") == REPORT_HOUR_UTC) & F.col("rain_24h").isNotNull())
            .select("wmo", F.to_date("time").alias("day"), F.col("rain_24h").alias("rain_mm"), "trace", "ingest_time")
            .withColumn("month", F.date_format("day", "yyyy-MM")))


def run(spark: SparkSession, args) -> dict:
    base = Path(args.delta_dir)
    if args.reset:
        for sub in ("vn/bronze/synop", "vn/silver/synop", "vn/gold/obs_rain_daily"):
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
              .where(F.col("wmo").isNotNull() & F.col("time").isNotNull())
              .withColumn("time", F.col("time").cast("timestamp"))
              .withColumn("ingest_time", F.col("ingest_time").cast("timestamp"))
              .withColumn("month", F.date_format("time", "yyyy-MM")))

    def process(batch, batch_id):
        t0 = time.time()
        batch = batch.persist()
        n_in = batch.count()
        if n_in == 0:
            batch.unpersist()
            return
        (batch.withColumn("processed_time", F.current_timestamp())
         .select(*FIELDS, "kafka_partition", "kafka_offset", "kafka_timestamp", "processed_time", "month")
         .write.format("delta").mode("append").save(p["bronze"]))
        s = latest(batch.select(*FIELDS, "month"))
        (DeltaTable.forPath(spark, p["silver"]).alias("t")
         .merge(s.alias("s"), "t.wmo = s.wmo AND t.time = s.time AND t.month = s.month")
         .whenMatchedUpdateAll(condition="s.ingest_time > t.ingest_time")
         .whenNotMatchedInsertAll().execute())
        g = daily(s).persist()
        (DeltaTable.forPath(spark, p["gold"]).alias("t")
         .merge(g.alias("s"), "t.wmo = s.wmo AND t.day = s.day AND t.month = s.month")
         .whenMatchedUpdateAll(condition="s.ingest_time > t.ingest_time")
         .whenNotMatchedInsertAll().execute())
        n_g = g.count()
        g.unpersist()
        batch.unpersist()
        stats["batches"] += 1
        stats["records"] += n_in
        stats["gold_rows"] += n_g
        print(f"[vn batch {batch_id}] {n_in:,} bản tin → gold {n_g:,} ngày mưa, {time.time() - t0:.1f} s", flush=True)

    writer = parsed.writeStream.foreachBatch(process).option("checkpointLocation", args.checkpoint)
    writer = writer.trigger(availableNow=True) if args.trigger == "available-now" else writer.trigger(processingTime=args.trigger)
    writer.start().awaitTermination()
    return stats


def main(argv=None):
    from rainfall.common.spark_common import spark_session
    run(spark_session("vn_synop_streaming"), parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
