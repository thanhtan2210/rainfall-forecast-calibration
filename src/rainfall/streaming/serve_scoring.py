"""Q2 của streaming_serve_score — chấm điểm: (trạm, ngày mục tiêu) bị chạm → gold.scores, rồi gold.skill_rolling.
Chi tiết: docstring của streaming_serve_score.py."""
import time
from datetime import timedelta

from delta.tables import DeltaTable
from pyspark.sql import Window
from pyspark.sql import functions as F

from rainfall.common.config import ROLL_DAYS, THRESHOLDS


def make_score(ctx):
    """Trả hàm foreachBatch score(batch, batch_id). ctx: spark, src, paths, cellmap, nea_for, has_nea, nea_path, models, stats."""
    spark, src, paths, cellmap, stats = ctx.spark, ctx.src, ctx.paths, ctx.cellmap, ctx.stats
    nea_for, has_nea, nea_path = ctx.nea_for, ctx.has_nea, ctx.nea_path
    ms = ctx.models
    mge, with_clim = ms.mge, ms.with_clim

    # ---------------- Q2: chấm điểm ------------------------------------------------------------------------------
    def score(batch, batch_id: int) -> None:
        t0 = time.time()
        keys = batch.select("station_id", "target_day_sgt").distinct().cache()
        n_keys = keys.count()
        if n_keys == 0:
            keys.unpersist()
            return
        days = [r[0] for r in keys.select("target_day_sgt").distinct().collect()]
        lab = (spark.read.format("delta").load(src["od"])
               .where(F.col("day_sgt").isin(days) & F.col("is_final") & F.col("is_label_valid"))
               .select("station_id", F.col("day_sgt").alias("target_day_sgt"), F.col("rain_mm").alias("obs_mm"))
               .join(keys, ["station_id", "target_day_sgt"]))
        fo = (spark.read.format("delta").load(paths["fo"]).where(F.col("target_day_sgt").isin(days))
              .select("station_id", "target_day_sgt", "lead_d", "issue_date_sgt", "model_version",
                      F.concat("model_version", F.lit("_"), "selection").alias("source"), "p_ge_1", "pred_mm",
                      "pred_median_mm", *[f"p_ge_{t}" for t in THRESHOLDS]))
        raw = (spark.read.format("delta").load(src["fd"])
               .where(F.col("is_complete") & F.col("target_day_sgt").isin(days))
               .join(F.broadcast(cellmap.select("model", "cell_id", "station_id")), ["model", "cell_id"])
               .select("station_id", "target_day_sgt", "lead_d", "issue_date_sgt", F.lit(None).cast("string").alias("model_version"),
                       F.concat(F.lit("raw_"), "model", F.lit("_"), "selection").alias("source"),
                       F.when(F.col("rain_mm") >= 1, 1.0).otherwise(0.0).alias("p_ge_1"),
                       F.col("rain_mm").alias("pred_mm"), F.col("rain_mm").alias("pred_median_mm"),
                       *[F.when(F.col("rain_mm") >= t, 1.0).otherwise(0.0).alias(f"p_ge_{t}") for t in THRESHOLDS]))
        allf = fo.unionByName(raw)
        if has_nea:                    # dự báo NEA (rainfall.streaming.streaming_fcst_nea): P ∈ {0, 1}, không có lượng mưa
            nea = (nea_for(spark.read.format("delta").load(nea_path).where(F.col("target_day_sgt").isin(days)))
                   .select("station_id", "target_day_sgt", "lead_d", "issue_date_sgt",
                           F.lit(None).cast("string").alias("model_version"), F.concat(F.lit("nea_"), "product").alias("source"),
                           "p_ge_1", F.lit(None).cast("double").alias("pred_mm"),
                           F.lit(None).cast("double").alias("pred_median_mm"),
                           *[F.lit(None).cast("double").alias(f"p_ge_{t}") for t in THRESHOLDS]))
            allf = allf.unionByName(nea)
        sc = with_clim(lab.join(allf, ["station_id", "target_day_sgt"]), "target_day_sgt")
        y = F.when(F.col("obs_mm") >= 1, 1.0).otherwise(0.0)
        sc = (sc.withColumn("y_ge_1", y).withColumn("err", F.col("pred_mm") - F.col("obs_mm"))
              .withColumn("abs_err", F.abs(F.col("pred_median_mm") - F.col("obs_mm")))
              .withColumn("brier", F.pow(F.col("p_ge_1") - F.col("y_ge_1"), 2))
              .withColumn("brier_clim", F.pow(F.col("p_clim") - F.col("y_ge_1"), 2))
              .withColumn("scored_time", F.current_timestamp())
              .withColumn("month", F.date_format("target_day_sgt", "yyyy-MM"))
              .drop("pred_clim_mm"))
        for t in THRESHOLDS:
            pc = (F.element_at(F.array(*[F.lit(float(v)) for v in mge[str(t)]]), F.month("target_day_sgt"))
                  if mge and str(t) in mge else F.lit(None).cast("double"))
            has = F.col(f"p_ge_{t}").isNotNull()
            sc = (sc.withColumn(f"y_ge_{t}", F.when(F.col("obs_mm") >= t, 1.0).otherwise(0.0))
                  .withColumn(f"brier_{t}", F.pow(F.col(f"p_ge_{t}") - F.col(f"y_ge_{t}"), 2))
                  .withColumn(f"p_clim_{t}", pc)
                  .withColumn(f"brier_clim_{t}", F.when(has, F.pow(F.col(f"p_clim_{t}") - F.col(f"y_ge_{t}"), 2))))
        # xóa điểm cũ của các khóa bị chạm rồi ghi lại (khóa mất nhãn hợp lệ → không còn điểm)
        (DeltaTable.forPath(spark, paths["sc"]).alias("t")
         .merge(keys.alias("k"), "t.station_id = k.station_id AND t.target_day_sgt = k.target_day_sgt")
         .whenMatchedDelete().execute())
        sc.write.format("delta").mode("append").save(paths["sc"])
        n_sc = spark.read.format("delta").load(paths["sc"]).where(F.col("target_day_sgt").isin(days)).count()

        # skill_rolling: window_end ∈ [min D, max D + 29] (không quá ngày có điểm lớn nhất)
        allsc = spark.read.format("delta").load(paths["sc"])
        dmin, dmax = min(days), max(days)
        last = allsc.agg(F.max("target_day_sgt")).first()[0]
        if last is None or last < dmin:
            keys.unpersist()
            print(f"[score {batch_id}] {n_keys:,} (trạm, ngày) bị chạm, chưa có điểm, {time.time() - t0:.1f} s", flush=True)
            return
        wend = min(last, dmax + timedelta(days=ROLL_DAYS - 1))
        ends = spark.sql(f"SELECT explode(sequence(DATE '{dmin}', DATE '{wend}')) AS window_end")
        w = (allsc.join(F.broadcast(ends), (allsc.target_day_sgt <= F.col("window_end"))
                        & (allsc.target_day_sgt > F.date_sub("window_end", ROLL_DAYS)))
             .select("window_end", "source", "lead_d", "p_ge_1", "y_ge_1", "brier", "brier_clim", "abs_err",
                     *[f"{c}_{t}" for t in THRESHOLDS for c in ("p_ge", "y_ge", "brier", "brier_clim")]))
        g = ["window_end", "source", "lead_d"]
        agg = w.groupBy(*g).agg(F.count("*").alias("n"), F.sum("y_ge_1").cast("long").alias("n_pos"),
                                F.avg("brier").alias("brier"), F.avg("brier_clim").alias("brier_clim"),
                                F.avg("abs_err").alias("mae"),
                                *[e for t in THRESHOLDS for e in (
                                    F.sum(F.when(F.col(f"p_ge_{t}").isNotNull(), F.col(f"y_ge_{t}"))).cast("long")
                                    .alias(f"n_pos_{t}"),
                                    F.avg(f"brier_{t}").alias(f"brier_{t}"), F.avg(f"brier_clim_{t}").alias(f"brier_clim_{t}"))])
        ties = (w.groupBy(*g, "p_ge_1").agg(F.count("*").alias("cnt"), F.sum("y_ge_1").alias("pos"))
                .withColumn("cum", F.sum("cnt").over(Window.partitionBy(*g).orderBy("p_ge_1")
                                                       .rowsBetween(Window.unboundedPreceding, Window.currentRow)))
                .withColumn("avg_rank", F.col("cum") - F.col("cnt") + (F.col("cnt") + 1) / 2.0)
                .groupBy(*g).agg(F.sum(F.col("pos") * F.col("avg_rank")).alias("rank_pos")))
        sk = (agg.join(ties, g)
              .withColumn("n_neg", F.col("n") - F.col("n_pos"))
              .withColumn("auc", F.when((F.col("n_pos") > 0) & (F.col("n_neg") > 0),
                                        (F.col("rank_pos") - F.col("n_pos") * (F.col("n_pos") + 1) / 2.0)
                                        / (F.col("n_pos") * F.col("n_neg"))))
              .withColumn("bss", F.when(F.col("brier_clim") > 0, 1 - F.col("brier") / F.col("brier_clim")))
              .select("*", *[F.when(F.col(f"brier_clim_{t}") > 0, 1 - F.col(f"brier_{t}") / F.col(f"brier_clim_{t}"))
                             .alias(f"bss_{t}") for t in THRESHOLDS])
              .withColumn("window_days", F.lit(ROLL_DAYS)).withColumn("updated_time", F.current_timestamp())
              .withColumn("month", F.date_format("window_end", "yyyy-MM"))
              .select("window_end", "window_days", "source", "lead_d", "n", "n_pos", "brier", "brier_clim", "bss", "auc",
                      "mae", "updated_time", "month",
                      *[f"{c}_{t}" for t in THRESHOLDS for c in ("n_pos", "brier", "brier_clim", "bss")]))
        (DeltaTable.forPath(spark, paths["sk"]).alias("t")
         .merge(sk.alias("s"), "t.window_end = s.window_end AND t.window_days = s.window_days AND t.source = s.source "
                               "AND t.lead_d = s.lead_d AND t.month = s.month")
         .whenMatchedUpdateAll().whenNotMatchedInsertAll().execute())
        keys.unpersist()
        stats["score_batches"] += 1
        stats["score_keys"] += n_keys
        print(f"[score {batch_id}] {n_keys:,} (trạm, ngày) bị chạm, {n_sc:,} điểm trên {len(days)} ngày, "
              f"skill_rolling {dmin} → {wend}, {time.time() - t0:.1f} s", flush=True)

    return score
