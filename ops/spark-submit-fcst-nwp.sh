#!/bin/sh
# Chạy job streaming fcst.nwp (streaming_fcst_nwp.py) trong container spark, cùng cấu hình bộ nhớ/gói với obs.rain.
# Không chạy đồng thời với job obs.rain trong cùng container: hai JVM vượt giới hạn 2300 MB.
SPARK_APP=/app/src/rainfall/streaming/streaming_fcst_nwp.py exec /app/ops/spark-submit-obs-rain.sh "$@"
