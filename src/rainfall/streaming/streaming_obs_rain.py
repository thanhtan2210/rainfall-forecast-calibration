"""Spark Structured Streaming: Kafka `obs.rain` → Delta bronze → silver 5 phút → silver giờ → gold ngày SGT.

Theo docs/design/data_flows.md mục 0.4, 1.5–1.7 (chạy trong container `spark`, xem docs/operations/streaming_setup.md):

  readStream(kafka obs.rain) → from_json → event_time LẤY TỪ BẢN GHI (không phải giờ xử lý)
    → foreachBatch:
        1. append vào bronze.obs_rain (kèm topic/partition/offset/timestamp Kafka, processed_time), partition event_date_sgt
        2. khử trùng lặp trong lô (bản mới nhất theo ingest_time) rồi MERGE vào silver.obs_rain_5min ON (station_id,
           event_time): thêm mới; đổi giá trị và ingest_time không cũ hơn → revision_count + 1
        3. tập khóa bị chạm → tính lại từ silver 5 phút: silver.obs_rain_hourly (station_id, hour_start_sgt) và
           gold.obs_rain_daily (station_id, day_sgt) rồi MERGE; is_label_valid = n_readings ≥ 274
        4. chốt ngày: is_final = true, finalized_time khi max event_time của silver ≥ 06:00 SGT ngày D+1 (Q3; theo
           event time nên replay và live như nhau; với replay đủ bronze D+1 trùng quy tắc của batch). Bảng gold bật
           Change Data Feed để job chấm điểm (streaming_serve_score.py) đọc các ngày vừa chốt/sửa.

Ngày/giờ SGT tính theo ĐẦU khoảng: start = event_time − interval_s (NEA: event_time là cuối khoảng, mục 0.1; câu hỏi
mở #1), cùng quy ước với rainfall.batch.transform_obs_rain nên bảng ngày so được với gold của batch.
Không có bước stateful (watermark + dropDuplicatesWithinWatermark): đã kiểm (2026-10-27) rằng dedup theo watermark trên
event_time LOẠI bản ghi có event_time cũ hơn watermark — replay/lấp khoảng trống chạy chồng với live bị rơi âm thầm, trái
docs/design/data_flows.md mục 0.4. Tính đúng dựa vào MERGE idempotent và việc tính lại toàn bộ khóa bị chạm, nên bản ghi đến
muộn bao lâu cũng được phản ánh; dedup trong lô đủ để bỏ bản trùng trong cùng micro-batch. `is_final` do job chốt 06:00 SGT D+1 đặt
(bước 4).

  spark-submit --master local[2] --conf spark.driver.memory=1g --packages <delta,kafka> streaming_obs_rain.py \
      [--trigger available-now|10 seconds] [--starting-offsets earliest] [--reset]
Bảng bronze tạo trước khi có cột processed_time được thêm cột tự động (mergeSchema).
"""
import argparse
import shutil
import sys
import time
from pathlib import Path

from delta.tables import DeltaTable
from pyspark.sql import SparkSession
from pyspark.sql import functions as F
from pyspark.sql import types as T

SLOTS_PER_DAY = 288
LABEL_MIN_READINGS = 274
SPIKE_MM = 50.0
from rainfall.common.config import SGT_ZONE as SGT

MSG_SCHEMA = T.StructType([
    T.StructField("schema_version", T.IntegerType()), T.StructField("source", T.StringType()),
    T.StructField("station_id", T.StringType()), T.StructField("event_time", T.StringType()),
    T.StructField("interval_s", T.IntegerType()), T.StructField("value_mm", T.DoubleType()),
    T.StructField("reading_type", T.StringType()), T.StructField("ingest_time", T.StringType()),
    T.StructField("producer_mode", T.StringType()), T.StructField("fetch_id", T.StringType()),
])


def create_tables(spark, base: Path) -> dict[str, str]:
    p = {"bronze": f"{base}/bronze/obs_rain", "s5": f"{base}/silver/obs_rain_5min",
         "sh": f"{base}/silver/obs_rain_hourly", "gd": f"{base}/gold/obs_rain_daily"}
    ts, st, dt, i, d, b = T.TimestampType(), T.StringType(), T.DateType(), T.IntegerType(), T.DoubleType(), T.BooleanType()

    def create(path, cols, part, cdf=False):
        t = DeltaTable.createIfNotExists(spark).location(path)
        for name, typ in cols:
            t = t.addColumn(name, typ)
        if cdf:
            t = t.property("delta.enableChangeDataFeed", "true")
        t.partitionedBy(part).execute()

    create(p["bronze"], [("schema_version", i), ("source", st), ("station_id", st), ("event_time", ts), ("interval_s", i),
                         ("value_mm", d), ("reading_type", st), ("ingest_time", ts), ("producer_mode", st), ("fetch_id", st),
                         ("kafka_topic", st), ("kafka_partition", i), ("kafka_offset", T.LongType()),
                         ("kafka_timestamp", ts), ("processed_time", ts), ("event_date_sgt", dt)], "event_date_sgt")
    create(p["s5"], [("station_id", st), ("event_time", ts), ("interval_s", i), ("value_mm", d), ("reading_type", st),
                     ("first_ingest_time", ts), ("last_ingest_time", ts), ("revision_count", i), ("day_sgt", dt),
                     ("hour_start_sgt", ts), ("qc_negative", b), ("qc_spike", b), ("event_month", st)], "event_month")
    create(p["sh"], [("station_id", st), ("hour_start_sgt", ts), ("hour_date_sgt", dt), ("rain_mm", d),
                     ("n_readings", T.LongType()), ("n_qc_fail", T.LongType()), ("last_ingest_time", ts),
                     ("event_month", st)], "event_month")
    create(p["gd"], [("station_id", st), ("day_sgt", dt), ("rain_mm", d), ("n_readings", T.LongType()),
                     ("completeness", d), ("max_5min_mm", d), ("wet_hours", T.LongType()), ("n_qc_fail", T.LongType()),
                     ("is_label_valid", b), ("is_final", b), ("finalized_time", ts), ("revision_count", i),
                     ("last_update_time", ts), ("month", st)], "month", cdf=True)   # CDF: kích hoạt chấm điểm
    return p


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bootstrap", default="kafka:19092")
    ap.add_argument("--topic", default="obs.rain")
    ap.add_argument("--delta-dir", default="/data/delta")
    ap.add_argument("--checkpoint", default="/data/delta/_checkpoints/obs_rain")
    ap.add_argument("--starting-offsets", default="earliest")
    ap.add_argument("--max-offsets-per-trigger", type=int, default=50000)
    ap.add_argument("--trigger", default="10 seconds", help="'available-now' (xử lý hết rồi thoát) hoặc chu kỳ, vd '10 seconds'")
    ap.add_argument("--reset", action="store_true", help="xóa checkpoint và bốn bảng Delta trước khi chạy")
    ap.add_argument("--cellmap", default="/data/ref/station_cell_map", help="tọa độ trạm cho QC spatial (obs_qc.py)")
    ap.add_argument("--qc-topic", default="obs.qc", help="topic Kafka cho cờ QC; '' = không gửi")
    ap.add_argument("--no-qc", action="store_true", help="bỏ bước QC (silver/obs_qc)")
    return ap.parse_args(argv)


def run(spark: SparkSession, args: argparse.Namespace) -> dict:
    """Chạy query tới khi xong (available-now) hoặc mãi (chu kỳ). Trả về thống kê để streaming_cycle.py ghi log."""
    base = Path(args.delta_dir)
    if args.reset:
        for sub in ("bronze/obs_rain", "silver/obs_rain_5min", "silver/obs_rain_hourly", "gold/obs_rain_daily"):
            shutil.rmtree(base / sub, ignore_errors=True)
        shutil.rmtree(args.checkpoint, ignore_errors=True)
    paths = create_tables(spark, base)
    stats = {"batches": 0, "records": 0, "finalized": 0, "qc_flags": 0}
    qc_pairs = None
    if not args.no_qc:
        from rainfall.streaming import obs_qc
        qc_pairs = obs_qc.neighbor_pairs(spark, args.cellmap).cache()

    raw = (spark.readStream.format("kafka").option("kafka.bootstrap.servers", args.bootstrap)
           .option("subscribe", args.topic).option("startingOffsets", args.starting_offsets)
           .option("maxOffsetsPerTrigger", args.max_offsets_per_trigger).option("failOnDataLoss", "false").load())
    parsed = (raw.select(F.from_json(F.col("value").cast("string"), MSG_SCHEMA).alias("r"),
                         F.col("topic").alias("kafka_topic"), F.col("partition").alias("kafka_partition"),
                         F.col("offset").alias("kafka_offset"), F.col("timestamp").alias("kafka_timestamp"))
              .select("r.*", "kafka_topic", "kafka_partition", "kafka_offset", "kafka_timestamp")
              .withColumn("event_time", F.col("event_time").cast("timestamp"))   # chuỗi ISO có offset → UTC
              .withColumn("ingest_time", F.col("ingest_time").cast("timestamp"))
              .where(F.col("station_id").isNotNull() & F.col("event_time").isNotNull())
              .withColumn("interval_s", F.coalesce("interval_s", F.lit(300))))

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
         .select("schema_version", "source", "station_id", "event_time", "interval_s", "value_mm", "reading_type",
                 "ingest_time", "producer_mode", "fetch_id", "kafka_topic", "kafka_partition", "kafka_offset",
                 "kafka_timestamp", "processed_time", "event_date_sgt")
         .write.format("delta").mode("append").option("mergeSchema", "true").save(paths["bronze"]))
        # 2. silver 5 phút (một dòng cho mỗi khóa trong lô; bản mới nhất theo ingest_time)
        s = (batch.groupBy("station_id", "event_time")
             .agg(F.max_by(F.struct("interval_s", "value_mm", "reading_type", "ingest_time"), "ingest_time").alias("x"),
                  F.min("ingest_time").alias("first_ingest_time"))
             .select("station_id", "event_time", "x.interval_s", "x.value_mm", "x.reading_type", "first_ingest_time",
                     F.col("x.ingest_time").alias("last_ingest_time"))
             .withColumn("revision_count", F.lit(0))
             .withColumn("_start", F.from_utc_timestamp(F.timestamp_seconds(F.unix_seconds("event_time") - F.col("interval_s")), SGT))
             .withColumn("day_sgt", F.to_date("_start")).withColumn("hour_start_sgt", F.date_trunc("hour", "_start"))
             .withColumn("qc_negative", F.coalesce(F.col("value_mm") < 0, F.lit(False)))
             .withColumn("qc_spike", F.coalesce(F.col("value_mm") > SPIKE_MM, F.lit(False)))
             .withColumn("event_month", F.date_format("_start", "yyyy-MM")).drop("_start").persist())
        (DeltaTable.forPath(spark, paths["s5"]).alias("t")
         .merge(s.alias("s"), "t.station_id = s.station_id AND t.event_time = s.event_time AND t.event_month = s.event_month")
         # Giá trị đổi và bản mới không cũ hơn → cập nhật, revision_count + 1.
         .whenMatchedUpdate(condition="NOT (t.value_mm <=> s.value_mm) AND s.last_ingest_time >= t.last_ingest_time",
                            set={"value_mm": "s.value_mm", "qc_negative": "s.qc_negative", "qc_spike": "s.qc_spike",
                                 "last_ingest_time": "s.last_ingest_time", "revision_count": "t.revision_count + 1"})
         # Giá trị không đổi nhưng bản mới hơn → chỉ nâng last_ingest_time. Thiếu nhánh này thì chuỗi sửa v1→v2→v1
         # mà bản v2 đến muộn nhất sẽ ghi đè v1 (kết quả phụ thuộc thứ tự đến; báo cáo Mệnh đề 1, giả thiết A2).
         .whenMatchedUpdate(condition="(t.value_mm <=> s.value_mm) AND s.last_ingest_time > t.last_ingest_time",
                            set={"last_ingest_time": "s.last_ingest_time"})
         .whenNotMatchedInsertAll().execute())
        # 3. tính lại các khóa bị chạm từ silver 5 phút
        months = [r[0] for r in s.select("event_month").distinct().collect()]
        silver5 = spark.read.format("delta").load(paths["s5"]).where(F.col("event_month").isin(months))
        keys_h = F.broadcast(s.select("station_id", "hour_start_sgt").distinct())
        qc_fail = (F.col("qc_negative") | F.col("qc_spike")).cast("int")
        hourly = (silver5.join(keys_h, ["station_id", "hour_start_sgt"]).groupBy("station_id", "hour_start_sgt")
                  .agg(F.round(F.sum("value_mm"), 3).alias("rain_mm"), F.count("value_mm").alias("n_readings"),
                       F.sum(qc_fail).alias("n_qc_fail"), F.max("last_ingest_time").alias("last_ingest_time"))
                  .withColumn("hour_date_sgt", F.to_date("hour_start_sgt"))
                  .withColumn("event_month", F.date_format("hour_start_sgt", "yyyy-MM")))
        (DeltaTable.forPath(spark, paths["sh"]).alias("t")
         .merge(hourly.alias("s"), "t.station_id = s.station_id AND t.hour_start_sgt = s.hour_start_sgt "
                                   "AND t.event_month = s.event_month")
         .whenMatchedUpdateAll().whenNotMatchedInsertAll().execute())
        keys_d = F.broadcast(s.select("station_id", "day_sgt").distinct())
        daily5 = (silver5.join(keys_d, ["station_id", "day_sgt"]).groupBy("station_id", "day_sgt")
                  .agg(F.round(F.sum("value_mm"), 3).alias("rain_mm"), F.count("value_mm").alias("n_readings"),
                       F.max("value_mm").alias("max_5min_mm"), F.sum(qc_fail).alias("n_qc_fail")))
        wet = (spark.read.format("delta").load(paths["sh"]).where(F.col("event_month").isin(months))
               .join(F.broadcast(s.select("station_id", F.col("day_sgt").alias("hour_date_sgt")).distinct()),
                     ["station_id", "hour_date_sgt"])
               .groupBy("station_id", F.col("hour_date_sgt").alias("day_sgt"))
               .agg(F.count(F.when(F.col("rain_mm") > 0, 1)).alias("wet_hours")))
        daily = (daily5.join(wet, ["station_id", "day_sgt"], "left")
                 .withColumn("wet_hours", F.coalesce("wet_hours", F.lit(0).cast("long")))
                 .withColumn("completeness", F.col("n_readings") / F.lit(float(SLOTS_PER_DAY)))
                 .withColumn("is_label_valid", F.col("n_readings") >= LABEL_MIN_READINGS)
                 .withColumn("is_final", F.lit(False)).withColumn("finalized_time", F.lit(None).cast("timestamp"))
                 .withColumn("revision_count", F.lit(0))
                 .withColumn("last_update_time", F.current_timestamp())
                 .withColumn("month", F.date_format("day_sgt", "yyyy-MM")))
        (DeltaTable.forPath(spark, paths["gd"]).alias("t")
         .merge(daily.alias("s"), "t.station_id = s.station_id AND t.day_sgt = s.day_sgt AND t.month = s.month")
         .whenMatchedUpdate(set={
             "rain_mm": "s.rain_mm", "n_readings": "s.n_readings", "completeness": "s.completeness",
             "max_5min_mm": "s.max_5min_mm", "wet_hours": "s.wet_hours", "n_qc_fail": "s.n_qc_fail",
             "is_label_valid": "s.is_label_valid", "last_update_time": "s.last_update_time",
             "revision_count": "t.revision_count + CASE WHEN NOT (t.rain_mm <=> s.rain_mm) OR t.n_readings <> s.n_readings "
                               "THEN 1 ELSE 0 END"})
         .whenNotMatchedInsertAll().execute())
        # 4. chốt ngày (Q3): D final khi dữ liệu đã tới 06:00 SGT D+1 theo event time (= 22:00Z ngày D)
        max_et = spark.read.format("delta").load(paths["s5"]).agg(F.max("event_time")).first()[0]
        n_final = 0
        if max_et is not None:
            gd = DeltaTable.forPath(spark, paths["gd"])
            cond = (~F.col("is_final")) & (F.to_utc_timestamp(F.to_timestamp(F.date_add("day_sgt", 1)) + F.expr("INTERVAL 6 HOURS"), SGT)
                                           <= F.lit(max_et))
            n_final = gd.toDF().where(cond).count()
            if n_final:
                gd.update(condition=cond, set={"is_final": F.lit(True), "finalized_time": F.current_timestamp()})
        # 5. QC (chỉ gắn cờ): tính lại các ngày bị chạm từ silver 5 phút / giờ
        n_qc = 0
        if qc_pairs is not None:
            days = [r[0] for r in s.select("day_sgt").distinct().collect()]
            n_qc = obs_qc.update(spark, str(base), days, qc_pairs, args.bootstrap, args.qc_topic or None)
            stats["qc_flags"] += n_qc
        n_s5, n_days = s.count(), daily.count()
        s.unpersist()
        batch.unpersist()
        stats["batches"] += 1
        stats["records"] += n_in
        stats["finalized"] += n_final
        print(f"[batch {batch_id}] {n_in:,} bản ghi → silver {n_s5:,} khóa, {n_days:,} (trạm, ngày) tính lại, "
              f"{n_final:,} chốt, {n_qc:,} cờ QC, {time.time() - t0:.1f} s", flush=True)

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
    run(spark_session("obs_rain_streaming"), parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
