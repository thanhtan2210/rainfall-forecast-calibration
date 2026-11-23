"""Spark Structured Streaming: Kafka `obs.met` (gió / nhiệt / ẩm 1 phút) → Delta bronze → silver 1 phút → gold giờ, ngày SGT.

Cùng khuôn với scripts/streaming_obs_rain.py (chạy trong chu kỳ scripts/streaming_cycle.py, trigger available-now):
  foreachBatch:
    1. append bronze.obs_met (kèm metadata Kafka), partition event_date_sgt
    2. khử trùng lặp trong lô (bản mới nhất theo ingest_time) → MERGE silver.obs_met_1min ON (station_id, variable,
       event_time); đổi giá trị với ingest_time không cũ hơn → revision_count + 1
    3. tính lại các (trạm, giờ) và (trạm, ngày) bị chạm từ silver → MERGE gold.obs_met_hourly, gold.obs_met_daily
    4. chốt ngày: is_final khi max event_time của silver ≥ 06:00 SGT ngày D+1 (như mưa)
Mốc: event_time = cuối phút; giờ/ngày SGT theo ĐẦU khoảng (event_time − 60 s), cùng quy ước với mưa.

Tổng hợp (n_* = số phút có giá trị của biến đó; ngày đủ khi n ≥ MIN_COVERAGE × 1440):
  nhiệt độ °C: mean/min/max; ẩm %: mean/min; tốc độ gió (NEA: trung bình 10 phút, knot → m/s × 0,514444): mean/max;
  hướng gió: trung bình VECTOR — u = −ws·sin(dir), v = −ws·cos(dir) (dir = hướng gió THỔI TỪ), dir_mean =
  atan2(−ū, −v̄) mod 360, 8 hướng N, NE, …, NW theo cung 45° quanh tâm; wind_steadiness = |(ū, v̄)| / mean(ws) ∈ [0, 1]
  (1 = gió một hướng). Chỉ ghép tốc độ và hướng cùng (trạm, phút).
Kiểm chứng: scripts/verify_met.py (tính lại từ bronze bằng DuckDB, không qua Spark).
"""
import argparse
import shutil
import sys
import time
from pathlib import Path

from delta.tables import DeltaTable
from pyspark.sql import SparkSession, functions as F, types as T

SGT = "Asia/Singapore"
KNOT_MS = 0.514444
MIN_COVERAGE = 0.9
SECTORS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]

MSG_SCHEMA = T.StructType([
    T.StructField("schema_version", T.IntegerType()), T.StructField("source", T.StringType()),
    T.StructField("variable", T.StringType()), T.StructField("station_id", T.StringType()),
    T.StructField("event_time", T.StringType()), T.StructField("interval_s", T.IntegerType()),
    T.StructField("value", T.DoubleType()), T.StructField("unit", T.StringType()),
    T.StructField("reading_type", T.StringType()), T.StructField("lat", T.DoubleType()),
    T.StructField("lon", T.DoubleType()), T.StructField("ingest_time", T.StringType()),
    T.StructField("producer_mode", T.StringType()), T.StructField("fetch_id", T.StringType()),
])


def create_tables(spark, base: Path) -> dict[str, str]:
    p = {"bronze": f"{base}/bronze/obs_met", "s1": f"{base}/silver/obs_met_1min",
         "gh": f"{base}/gold/obs_met_hourly", "gd": f"{base}/gold/obs_met_daily"}
    ts, st, dt, i, d, b, L = (T.TimestampType(), T.StringType(), T.DateType(), T.IntegerType(), T.DoubleType(),
                              T.BooleanType(), T.LongType())

    def create(path, cols, part):
        t = DeltaTable.createIfNotExists(spark).location(path)
        for name, typ in cols:
            t = t.addColumn(name, typ)
        t.partitionedBy(part).execute()

    agg = [("t_mean", d), ("t_min", d), ("t_max", d), ("rh_mean", d), ("rh_min", d), ("ws_mean_ms", d), ("ws_max_ms", d),
           ("u_mean", d), ("v_mean", d), ("wind_dir_deg", d), ("wind_dir_8", st), ("wind_steadiness", d),
           ("n_t", L), ("n_rh", L), ("n_ws", L), ("n_wd", L), ("n_wind", L)]
    create(p["bronze"], [("schema_version", i), ("source", st), ("variable", st), ("station_id", st), ("event_time", ts),
                         ("interval_s", i), ("value", d), ("unit", st), ("reading_type", st), ("lat", d), ("lon", d),
                         ("ingest_time", ts), ("producer_mode", st), ("fetch_id", st), ("kafka_topic", st),
                         ("kafka_partition", i), ("kafka_offset", L), ("kafka_timestamp", ts), ("processed_time", ts),
                         ("event_date_sgt", dt)], "event_date_sgt")
    create(p["s1"], [("station_id", st), ("variable", st), ("event_time", ts), ("value", d), ("unit", st), ("lat", d),
                     ("lon", d), ("first_ingest_time", ts), ("last_ingest_time", ts), ("revision_count", i),
                     ("day_sgt", dt), ("hour_start_sgt", ts), ("event_month", st)], "event_month")
    create(p["gh"], [("station_id", st), ("hour_start_sgt", ts), ("hour_date_sgt", dt), ("lat", d), ("lon", d), *agg,
                     ("last_update_time", ts), ("event_month", st)], "event_month")
    create(p["gd"], [("station_id", st), ("day_sgt", dt), ("lat", d), ("lon", d), *agg, ("is_complete", b),
                     ("is_final", b), ("finalized_time", ts), ("last_update_time", ts), ("month", st)], "month")
    return p


def aggregate(silver, key: str):
    """silver 1 phút (dạng dài) → một dòng cho mỗi (station_id, key). Dùng chung cho giờ và ngày."""
    wide = (silver.groupBy("station_id", key, "event_time")
            .agg(*[F.max(F.when(F.col("variable") == v, F.col("value"))).alias(v) for v in
                   ("air_temperature", "relative_humidity", "wind_speed", "wind_direction")],
                 F.max("lat").alias("lat"), F.max("lon").alias("lon"))
            .withColumn("ws", F.col("wind_speed") * KNOT_MS)
            .withColumn("_pair", F.col("ws").isNotNull() & F.col("wind_direction").isNotNull())
            .withColumn("u", F.when(F.col("_pair"), -F.col("ws") * F.sin(F.radians("wind_direction"))))
            .withColumn("v", F.when(F.col("_pair"), -F.col("ws") * F.cos(F.radians("wind_direction"))))
            .withColumn("ws_pair", F.when(F.col("_pair"), F.col("ws"))))
    g = (wide.groupBy("station_id", key)
         .agg(F.max("lat").alias("lat"), F.max("lon").alias("lon"),
              F.round(F.avg("air_temperature"), 4).alias("t_mean"), F.min("air_temperature").alias("t_min"),
              F.max("air_temperature").alias("t_max"), F.round(F.avg("relative_humidity"), 4).alias("rh_mean"),
              F.min("relative_humidity").alias("rh_min"), F.round(F.avg("ws"), 4).alias("ws_mean_ms"),
              F.round(F.max("ws"), 4).alias("ws_max_ms"), F.avg("u").alias("u_mean"), F.avg("v").alias("v_mean"),
              F.avg("ws_pair").alias("_ws_pair"),
              F.count("air_temperature").alias("n_t"), F.count("relative_humidity").alias("n_rh"),
              F.count("wind_speed").alias("n_ws"), F.count("wind_direction").alias("n_wd"), F.count("u").alias("n_wind")))
    deg = F.pmod(F.degrees(F.atan2(-F.col("u_mean"), -F.col("v_mean"))), F.lit(360.0))
    sector = F.element_at(F.array(*[F.lit(s) for s in SECTORS]),
                          (F.floor(F.pmod(F.col("wind_dir_deg") + 22.5, F.lit(360.0)) / 45) + 1).cast("int"))
    return (g.withColumn("wind_dir_deg", F.when(F.col("n_wind") > 0, F.round(deg, 2)))
            .withColumn("wind_dir_8", F.when(F.col("n_wind") > 0, sector))
            .withColumn("wind_steadiness", F.when(F.col("_ws_pair") > 0, F.round(
                F.sqrt(F.col("u_mean") ** 2 + F.col("v_mean") ** 2) / F.col("_ws_pair"), 4)))
            .withColumn("u_mean", F.round("u_mean", 4)).withColumn("v_mean", F.round("v_mean", 4))
            .drop("_ws_pair"))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bootstrap", default="kafka:19092")
    ap.add_argument("--topic", default="obs.met")
    ap.add_argument("--delta-dir", default="/data/delta")
    ap.add_argument("--checkpoint", default="/data/delta/_checkpoints/obs_met")
    ap.add_argument("--starting-offsets", default="earliest")
    ap.add_argument("--max-offsets-per-trigger", type=int, default=100000)
    ap.add_argument("--trigger", default="available-now")
    ap.add_argument("--reset", action="store_true", help="xóa checkpoint và bốn bảng Delta met trước khi chạy")
    return ap.parse_args(argv)


def run(spark: SparkSession, args: argparse.Namespace) -> dict:
    base = Path(args.delta_dir)
    if args.reset:
        for sub in ("bronze/obs_met", "silver/obs_met_1min", "gold/obs_met_hourly", "gold/obs_met_daily"):
            shutil.rmtree(base / sub, ignore_errors=True)
        shutil.rmtree(args.checkpoint, ignore_errors=True)
    paths = create_tables(spark, base)
    stats = {"batches": 0, "records": 0, "finalized": 0}
    raw = (spark.readStream.format("kafka").option("kafka.bootstrap.servers", args.bootstrap)
           .option("subscribe", args.topic).option("startingOffsets", args.starting_offsets)
           .option("maxOffsetsPerTrigger", args.max_offsets_per_trigger).option("failOnDataLoss", "false").load())
    parsed = (raw.select(F.from_json(F.col("value").cast("string"), MSG_SCHEMA).alias("r"),
                         F.col("topic").alias("kafka_topic"), F.col("partition").alias("kafka_partition"),
                         F.col("offset").alias("kafka_offset"), F.col("timestamp").alias("kafka_timestamp"))
              .select("r.*", "kafka_topic", "kafka_partition", "kafka_offset", "kafka_timestamp")
              .withColumn("event_time", F.col("event_time").cast("timestamp"))
              .withColumn("ingest_time", F.col("ingest_time").cast("timestamp"))
              .where(F.col("station_id").isNotNull() & F.col("event_time").isNotNull() & F.col("variable").isNotNull())
              .withColumn("interval_s", F.coalesce("interval_s", F.lit(60))))

    def process(batch, batch_id: int) -> None:
        t0 = time.time()
        batch = batch.persist()
        n_in = batch.count()
        if n_in == 0:
            batch.unpersist()
            return
        # 1. bronze
        (batch.withColumn("event_date_sgt", F.to_date(F.from_utc_timestamp("event_time", SGT)))
         .withColumn("processed_time", F.current_timestamp())
         .select("schema_version", "source", "variable", "station_id", "event_time", "interval_s", "value", "unit",
                 "reading_type", "lat", "lon", "ingest_time", "producer_mode", "fetch_id", "kafka_topic",
                 "kafka_partition", "kafka_offset", "kafka_timestamp", "processed_time", "event_date_sgt")
         .write.format("delta").mode("append").save(paths["bronze"]))
        # 2. silver 1 phút
        s = (batch.groupBy("station_id", "variable", "event_time")
             .agg(F.max_by(F.struct("interval_s", "value", "unit", "lat", "lon", "ingest_time"), "ingest_time").alias("x"),
                  F.min("ingest_time").alias("first_ingest_time"))
             .select("station_id", "variable", "event_time", "x.interval_s", "x.value", "x.unit", "x.lat", "x.lon",
                     "first_ingest_time", F.col("x.ingest_time").alias("last_ingest_time"))
             .withColumn("revision_count", F.lit(0))
             .withColumn("_start", F.from_utc_timestamp(F.timestamp_seconds(F.unix_seconds("event_time") - F.col("interval_s")), SGT))
             .withColumn("day_sgt", F.to_date("_start")).withColumn("hour_start_sgt", F.date_trunc("hour", "_start"))
             .withColumn("event_month", F.date_format("_start", "yyyy-MM")).drop("_start", "interval_s").persist())
        (DeltaTable.forPath(spark, paths["s1"]).alias("t")
         .merge(s.alias("s"), "t.station_id = s.station_id AND t.variable = s.variable AND t.event_time = s.event_time "
                              "AND t.event_month = s.event_month")
         .whenMatchedUpdate(condition="NOT (t.value <=> s.value) AND s.last_ingest_time >= t.last_ingest_time",
                            set={"value": "s.value", "last_ingest_time": "s.last_ingest_time",
                                 "revision_count": "t.revision_count + 1"})
         .whenNotMatchedInsertAll().execute())
        # 3. tính lại giờ / ngày bị chạm
        months = [r[0] for r in s.select("event_month").distinct().collect()]
        silver = spark.read.format("delta").load(paths["s1"]).where(F.col("event_month").isin(months))
        hourly = (aggregate(silver.join(F.broadcast(s.select("station_id", "hour_start_sgt").distinct()),
                                        ["station_id", "hour_start_sgt"]), "hour_start_sgt")
                  .withColumn("hour_date_sgt", F.to_date("hour_start_sgt"))
                  .withColumn("last_update_time", F.current_timestamp())
                  .withColumn("event_month", F.date_format("hour_start_sgt", "yyyy-MM")))
        (DeltaTable.forPath(spark, paths["gh"]).alias("t")
         .merge(hourly.alias("s"), "t.station_id = s.station_id AND t.hour_start_sgt = s.hour_start_sgt "
                                   "AND t.event_month = s.event_month")
         .whenMatchedUpdateAll().whenNotMatchedInsertAll().execute())
        need = MIN_COVERAGE * 1440
        daily = (aggregate(silver.join(F.broadcast(s.select("station_id", "day_sgt").distinct()), ["station_id", "day_sgt"]),
                           "day_sgt")
                 .withColumn("is_complete", (F.col("n_t") >= need) & (F.col("n_rh") >= need) & (F.col("n_wind") >= need))
                 .withColumn("is_final", F.lit(False)).withColumn("finalized_time", F.lit(None).cast("timestamp"))
                 .withColumn("last_update_time", F.current_timestamp())
                 .withColumn("month", F.date_format("day_sgt", "yyyy-MM")))
        cols = [c for c in daily.columns if c not in ("station_id", "day_sgt", "month", "is_final", "finalized_time")]
        (DeltaTable.forPath(spark, paths["gd"]).alias("t")
         .merge(daily.alias("s"), "t.station_id = s.station_id AND t.day_sgt = s.day_sgt AND t.month = s.month")
         .whenMatchedUpdate(set={c: f"s.{c}" for c in cols}).whenNotMatchedInsertAll().execute())
        # 4. chốt ngày
        max_et = spark.read.format("delta").load(paths["s1"]).agg(F.max("event_time")).first()[0]
        n_final = 0
        if max_et is not None:
            gd = DeltaTable.forPath(spark, paths["gd"])
            cond = (~F.col("is_final")) & (F.to_utc_timestamp(F.to_timestamp(F.date_add("day_sgt", 1)) + F.expr("INTERVAL 6 HOURS"), SGT)
                                           <= F.lit(max_et))
            n_final = gd.toDF().where(cond).count()
            if n_final:
                gd.update(condition=cond, set={"is_final": F.lit(True), "finalized_time": F.current_timestamp()})
        n_s, n_d = s.count(), daily.count()
        s.unpersist()
        batch.unpersist()
        stats["batches"] += 1
        stats["records"] += n_in
        stats["finalized"] += n_final
        print(f"[met batch {batch_id}] {n_in:,} bản ghi → silver {n_s:,} khóa, {n_d:,} (trạm, ngày) tính lại, "
              f"{n_final:,} chốt, {time.time() - t0:.1f} s", flush=True)

    writer = parsed.writeStream.foreachBatch(process).option("checkpointLocation", args.checkpoint)
    writer = writer.trigger(availableNow=True) if args.trigger == "available-now" else writer.trigger(processingTime=args.trigger)
    writer.start().awaitTermination()
    return stats


def main(argv: list[str] | None = None) -> None:
    from spark_common import spark_session
    run(spark_session("obs_met_streaming"), parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
