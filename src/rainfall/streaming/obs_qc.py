"""QC trực tuyến cho NEA rainfall (gọi từ streaming_obs_rain.py sau mỗi micro-batch) → Delta silver/obs_qc + Kafka obs.qc.

Chỉ GẮN CỜ, không đổi silver/gold hay nhãn (is_label_valid). Quy tắc chỉ dựa vào dữ liệu (không theo giờ xử lý), nên kết quả
tất định: replay hay live cho cùng bảng, và rainfall.verify.verify_qc tính lại độc lập bằng DuckDB để so.

  check    điều kiện (theo từng trạm)                                              window_start → window_end
  stuck    ≥ STUCK_SLOTS mốc 5 phút LIÊN TIẾP (cách nhau đúng 300 s) cùng giá trị > 0   mốc đầu → mốc cuối của chuỗi
  spike    value_mm > SPIKE_MM trong một mốc 5 phút                                 mốc đó → mốc đó
  gap      theo từng ngày D: trạm có mốc trong D − 1..D + 1, trên lưới 288 mốc của D      mốc thiếu đầu → mốc thiếu cuối
           (tới mốc lớn nhất đã có) thiếu > GAP_S / 300 mốc liên tiếp, trong lúc ≥ GAP_COVERAGE   (trong ngày D)
           × (số trạm có mốc trong D − 1) trạm KHÁC có mốc → lỗi trạm, không phải lỗi nguồn.
           Khoảng trống nhiều ngày → một cờ mỗi ngày; trạm đang im lặng được gắn cờ ngay (live).
  spatial  giờ có mưa ≥ SPATIAL_MM và ≥ SPATIAL_MIN_NB trạm trong bán kính             đầu giờ → đầu giờ + 1 h
           SPATIAL_KM có số liệu giờ đó, tất cả đều 0 mm

Ngày QC (qc_day_sgt) = ngày SGT của window_start. Mỗi lần gọi tính lại các ngày bị chạm CỘNG ngày liền trước (chuỗi kẹt /
khoảng trống vắt qua nửa đêm), trên dữ liệu ngày đó ± 1 ngày, rồi xóa + ghi lại các ngày đó (idempotent).
"""
from datetime import date, timedelta
from math import asin, cos, radians, sin, sqrt

from delta.tables import DeltaTable
from pyspark.sql import Window
from pyspark.sql import functions as F
from pyspark.sql import types as T

from rainfall.common.config import SGT_ZONE as SGT
from rainfall.common.qc_rules import GAP_COVERAGE, GAP_S, SPATIAL_KM, SPATIAL_MIN_NB, SPATIAL_MM, SPIKE_MM, STUCK_SLOTS

QC_COLS = [("station_id", T.StringType()), ("check", T.StringType()), ("window_start", T.TimestampType()),
           ("window_end", T.TimestampType()), ("value", T.DoubleType()), ("n", T.LongType()),
           ("qc_day_sgt", T.DateType()), ("detected_time", T.TimestampType()), ("month", T.StringType())]


def haversine_km(a, b) -> float:
    (la1, lo1), (la2, lo2) = a, b
    h = sin(radians(la2 - la1) / 2) ** 2 + cos(radians(la1)) * cos(radians(la2)) * sin(radians(lo2 - lo1) / 2) ** 2
    return 2 * 6371.0 * asin(sqrt(h))


def neighbor_pairs(spark, cellmap: str):
    """(station_id, nb_id) trong bán kính SPATIAL_KM, từ tọa độ trạm của station_cell_map (~100 trạm → tính trên driver)."""
    rows = (spark.read.parquet(cellmap).select("station_id", "station_lat", "station_lon")
            .dropDuplicates(["station_id"]).collect())
    xy = {r.station_id: (r.station_lat, r.station_lon) for r in rows if r.station_lat is not None}
    pairs = [(a, b) for a in xy for b in xy if a != b and haversine_km(xy[a], xy[b]) <= SPATIAL_KM]
    return spark.createDataFrame(pairs, "station_id string, nb_id string")


def create_table(spark, path: str) -> None:
    t = DeltaTable.createIfNotExists(spark).location(path)
    for name, typ in QC_COLS:
        t = t.addColumn(name, typ)
    t.partitionedBy("month").execute()


def gap_flags(spark, s5, days: list[date]):
    """gap theo TỪNG NGÀY D (chỉ phụ thuộc dữ liệu D − 1..D + 1 → tính lại ngày bị chạm là đủ):
    trạm có mốc trong D − 1..D + 1; lưới 288 mốc 5 phút của D (00:05 … 24:00 SGT, tới mốc lớn nhất đã có);
    chuỗi > GAP_S / 300 mốc thiếu liên tiếp trong lúc ≥ GAP_COVERAGE × (số trạm có mốc trong ngày D, trừ chính nó)
    trạm khác có mốc trong chuỗi đó. Khoảng trống nhiều ngày → một cờ mỗi ngày."""
    slots_gap = GAP_S // 300
    max_t = s5.agg(F.max("event_time")).first()[0]
    dd = spark.createDataFrame([(d,) for d in days], "d date")
    slots = (dd.withColumn("t", F.explode(F.sequence(
                 F.to_utc_timestamp(F.to_timestamp("d") + F.expr("INTERVAL 5 MINUTES"), SGT),
                 F.to_utc_timestamp(F.to_timestamp(F.date_add("d", 1)), SGT), F.expr("INTERVAL 5 MINUTES"))))
             .where(F.col("t") <= F.lit(max_t)))
    obs = s5.select("station_id", F.col("event_time").alias("t"), F.lit(1).alias("seen"))
    sday = F.to_date(F.from_utc_timestamp("event_time", SGT))
    active = (s5.select("station_id", sday.alias("od")).distinct().crossJoin(dd)
              .where(F.datediff("od", "d").between(-1, 1)).select("station_id", "d").distinct())
    n_day = s5.groupBy(sday.alias("d")).agg(F.countDistinct("station_id").alias("n_day"))
    grid = (active.join(slots, "d").join(obs, ["station_id", "t"], "left")
            .withColumn("miss", F.col("seen").isNull().cast("int")))
    w = Window.partitionBy("station_id", "d").orderBy("t")
    # gaps-and-islands: hiệu hai row_number không đổi trong một chuỗi mốc thiếu liên tiếp
    runs = (grid.withColumn("grp", F.row_number().over(w)
                            - F.row_number().over(Window.partitionBy("station_id", "d", "miss").orderBy("t")))
            .where("miss = 1").groupBy("station_id", "d", "grp")
            .agg(F.min("t").alias("window_start"), F.max("t").alias("window_end"), F.count("*").alias("slots"))
            .where(F.col("slots") > slots_gap))
    others = obs.select(F.col("station_id").alias("o_id"), F.col("t").alias("o_t"))
    cov = (F.broadcast(runs).join(others, (F.col("o_id") != F.col("station_id"))
                                  & F.col("o_t").between(F.col("window_start"), F.col("window_end")), "left")
           .groupBy("station_id", "d", "window_start", "window_end", "slots")
           .agg(F.countDistinct("o_id").alias("n_other")).join(n_day, "d"))
    return (cov.where(F.col("n_other") >= F.lit(GAP_COVERAGE) * F.greatest(F.col("n_day") - 1, F.lit(1)))
            .select("station_id", F.lit("gap").alias("check"), "window_start", "window_end",
                    (F.col("slots") * 5.0).alias("value"), F.col("n_other").cast("long").alias("n")))


def compute(spark, s5_path: str, sh_path: str, days: list[date], pairs):
    lo, hi = min(days) - timedelta(days=1), max(days) + timedelta(days=1)
    months = sorted({(lo + timedelta(days=i)).strftime("%Y-%m") for i in range((hi - lo).days + 1)})
    s5 = (spark.read.format("delta").load(s5_path)
          .where(F.col("event_month").isin(months) & F.col("day_sgt").between(lo, hi))
          .select("station_id", "event_time", "value_mm"))
    w = Window.partitionBy("station_id").orderBy("event_time")
    x = (s5.withColumn("prev_t", F.lag("event_time").over(w)).withColumn("prev_v", F.lag("value_mm").over(w))
         .withColumn("dt", F.unix_seconds("event_time") - F.unix_seconds("prev_t")))
    # stuck: chuỗi liên tiếp cùng giá trị
    brk = (F.col("prev_t").isNull() | (F.col("dt") != 300) | ~F.col("value_mm").eqNullSafe(F.col("prev_v"))).cast("int")
    runs = (x.withColumn("run", F.sum(brk).over(w.rowsBetween(Window.unboundedPreceding, 0)))
            .groupBy("station_id", "run")
            .agg(F.min("event_time").alias("window_start"), F.max("event_time").alias("window_end"),
                 F.first("value_mm").alias("value"), F.count("*").alias("n"))
            .where((F.col("value") > 0) & (F.col("n") >= STUCK_SLOTS))
            .select("station_id", F.lit("stuck").alias("check"), "window_start", "window_end", "value", "n"))
    spikes = (s5.where(F.col("value_mm") > SPIKE_MM)
              .select("station_id", F.lit("spike").alias("check"), F.col("event_time").alias("window_start"),
                      F.col("event_time").alias("window_end"), F.col("value_mm").alias("value"), F.lit(1).cast("long").alias("n")))
    gaps = gap_flags(spark, s5, days)
    # spatial: mưa lớn một mình giữa các trạm lân cận khô
    sh = (spark.read.format("delta").load(sh_path)
          .where(F.col("event_month").isin(months) & F.col("hour_date_sgt").between(lo, hi) & (F.col("n_readings") > 0))
          .select("station_id", "hour_start_sgt", "rain_mm"))
    nb = sh.select(F.col("station_id").alias("nb_id"), "hour_start_sgt", F.col("rain_mm").alias("nb_mm"))
    spatial = (sh.where(F.col("rain_mm") >= SPATIAL_MM).join(F.broadcast(pairs), "station_id")
               .join(nb, ["nb_id", "hour_start_sgt"])
               .groupBy("station_id", "hour_start_sgt", "rain_mm")
               .agg(F.count("*").alias("n"), F.max("nb_mm").alias("nb_max"))
               .where((F.col("n") >= SPATIAL_MIN_NB) & (F.col("nb_max") == 0))
               .select("station_id", F.lit("spatial").alias("check"),
                       F.to_utc_timestamp("hour_start_sgt", SGT).alias("window_start"),
                       (F.to_utc_timestamp("hour_start_sgt", SGT) + F.expr("INTERVAL 1 HOUR")).alias("window_end"),
                       F.col("rain_mm").alias("value"), "n"))
    out = runs.unionByName(spikes).unionByName(gaps).unionByName(spatial)
    day = F.to_date(F.from_utc_timestamp("window_start", SGT))
    return (out.withColumn("qc_day_sgt", day).where(F.col("qc_day_sgt").isin(days))
            .withColumn("value", F.round("value", 3))
            .withColumn("detected_time", F.current_timestamp())
            .withColumn("month", F.date_format("qc_day_sgt", "yyyy-MM")))


def update(spark, base: str, touched_days: list[date], pairs, bootstrap: str | None, topic: str | None) -> int:
    """Tính lại QC cho các ngày bị chạm (+ ngày trước), xóa + ghi lại; gửi các cờ vào Kafka. Trả về số cờ."""
    path = f"{base}/silver/obs_qc"
    create_table(spark, path)
    days = sorted({d for t in touched_days for d in (t, t - timedelta(days=1))})
    qc = compute(spark, f"{base}/silver/obs_rain_5min", f"{base}/silver/obs_rain_hourly", days, pairs).persist()
    months = sorted({d.strftime("%Y-%m") for d in days})
    (DeltaTable.forPath(spark, path)
     .delete(F.col("month").isin(months) & F.col("qc_day_sgt").isin(days)))
    qc.select(*[c for c, _ in QC_COLS]).write.format("delta").mode("append").save(path)
    n = qc.count()
    if n and bootstrap and topic:
        (qc.select(F.col("station_id").alias("key"),
                   F.to_json(F.struct("station_id", "check", "window_start", "window_end", "value", "n", "qc_day_sgt"))
                   .alias("value"))
         .write.format("kafka").option("kafka.bootstrap.servers", bootstrap).option("topic", topic).save())
    qc.unpersist()
    return n


def main() -> None:
    """Tính lại QC cho một khoảng ngày (sau khi đổi quy tắc), không cần replay:
      SPARK_APP=/app/src/rainfall/streaming/obs_qc.py /app/ops/spark-submit-obs-rain.sh --start 2026-09-01 --end 2026-11-23"""
    import argparse

    from rainfall.common.spark_common import spark_session
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--delta-dir", default="/data/delta")
    ap.add_argument("--cellmap", default="/data/ref/station_cell_map")
    ap.add_argument("--chunk-days", type=int, default=7)
    args = ap.parse_args()
    spark = spark_session("obs_qc_recompute")
    pairs = neighbor_pairs(spark, args.cellmap).cache()
    d, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    while d <= end:
        days = [d + timedelta(days=i) for i in range(args.chunk_days) if d + timedelta(days=i) <= end]
        n = update(spark, args.delta_dir, days, pairs, None, None)   # không gửi lại Kafka
        print(f"QC {days[0]} → {days[-1]}: {n} cờ", flush=True)
        d = days[-1] + timedelta(days=1)


if __name__ == "__main__":
    main()
