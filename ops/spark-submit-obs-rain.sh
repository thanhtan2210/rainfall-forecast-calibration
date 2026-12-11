#!/bin/sh
# Chạy một job Spark trong container spark (local[2]); đối số truyền thẳng cho job. Mặc định streaming_obs_rain;
# SPARK_APP=/app/src/rainfall/streaming/<job>.py đổi job (chu kỳ live: streaming_cycle.py).
# Phiên bản ghim tương thích nhau: Spark 3.5.3 / Scala 2.12 ↔ delta-spark 3.2.1 ↔ spark-sql-kafka-0-10 3.5.3.
# Đổi sang cluster: thay --master local[2] bằng --master spark://<master>:7077 (xem docs/operations/streaming_setup.md).
# Bộ nhớ: container giới hạn 2300 MB nên heap + phần ngoài heap phải nằm dưới mức đó. Đo bằng NMT (2026-10-27): ngoài heap
# JVM ~550 MB (metaspace ~170, code ~100, GC ~80, thread ~40...), native ngoài NMT ~150 MB, Python driver ~85 MB; với heap
# 1536m container bị OOM-kill ở lô thứ 13 của replay tháng 9. Heap 1g + chặn trên metaspace/code cache/direct memory.
MASTER="${SPARK_MASTER:-local[2]}"
APP="${SPARK_APP:-/app/src/rainfall/streaming/streaming_obs_rain.py}"
export MALLOC_ARENA_MAX=2
exec /opt/spark/bin/spark-submit \
  --master "$MASTER" \
  --conf spark.driver.memory="${SPARK_DRIVER_MEMORY:-1g}" \
  --conf "spark.driver.extraJavaOptions=-XX:MaxMetaspaceSize=256m -XX:ReservedCodeCacheSize=160m -XX:MaxDirectMemorySize=256m" \
  --conf spark.jars.ivy=/ivy \
  --conf spark.executorEnv.PYTHONPATH="${PYTHONPATH:-/app/src}" \
  --packages io.delta:delta-spark_2.12:3.2.1,org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.3 \
  "$APP" "$@"
