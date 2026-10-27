#!/bin/sh
# Chạy job streaming obs.rain trong container spark (local[2]); đối số truyền thẳng cho streaming_obs_rain.py.
# Phiên bản ghim tương thích nhau: Spark 3.5.3 / Scala 2.12 ↔ delta-spark 3.2.1 ↔ spark-sql-kafka-0-10 3.5.3.
# Đổi sang cluster: thay --master local[2] bằng --master spark://<master>:7077 (xem docs/streaming_setup.md).
MASTER="${SPARK_MASTER:-local[2]}"
exec /opt/spark/bin/spark-submit \
  --master "$MASTER" \
  --conf spark.driver.memory=1536m \
  --conf spark.jars.ivy=/ivy \
  --packages io.delta:delta-spark_2.12:3.2.1,org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.3 \
  /app/streaming_obs_rain.py "$@"
