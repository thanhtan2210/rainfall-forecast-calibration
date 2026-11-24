"""SparkSession dùng chung cho các job streaming (streaming_obs_rain/fcst_nwp/serve_score và streaming_cycle).

Một chỗ cấu hình để chạy riêng từng job hay chạy cả chu kỳ trong một JVM (streaming_cycle.py) đều giống nhau.
"""
from pyspark.sql import SparkSession


def spark_session(app: str) -> SparkSession:
    spark = (SparkSession.builder.appName(app)
             .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
             .config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog")
             .config("spark.sql.session.timeZone", "UTC")
             .config("spark.sql.shuffle.partitions", "4")
             .config("spark.ui.enabled", "false")
             .config("spark.databricks.delta.snapshotPartitions", "2")
             .config("spark.sql.streaming.stateStore.providerClass",
                     "org.apache.spark.sql.execution.streaming.state.HDFSBackedStateStoreProvider")
             .getOrCreate())
    spark.sparkContext.setLogLevel("WARN")
    return spark
