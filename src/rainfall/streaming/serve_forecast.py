"""Q1 của streaming_serve_score — áp mô hình: CDF gold.fcst_nwp_daily → gold.forecast_out (MERGE chỉ insert).
Chi tiết thuật toán: docstring của streaming_serve_score.py."""
import math
import time

from delta.tables import DeltaTable
from pyspark.sql import functions as F

from rainfall.common.config import SGT_ZONE as SGT
from rainfall.common.config import SHRINK_VERSION, SHRINK_W, THRESHOLDS

ACTIVE_DAYS = 30
OBS_CUTOFF_MIN = 10


def make_serve(ctx):
    """Trả hàm foreachBatch serve(batch, batch_id). ctx: spark, src, paths, stations, cellmap, models (ModelSet), stats."""
    spark, src, paths, stations, cellmap, stats = ctx.spark, ctx.src, ctx.paths, ctx.stations, ctx.cellmap, ctx.stats
    ms = ctx.models
    model, MODELS, LEADS, mv, shadows = ms.model, ms.MODELS, ms.LEADS, ms.mv, ms.shadows
    with_clim, lin, heads_p = ms.with_clim, ms.lin, ms.heads_p

    def max_et(path):
        return spark.read.format("delta").load(path).agg(F.max("event_time")).first()[0]

    # ---------------- Q1: áp mô hình -----------------------------------------------------------------------------
    def serve(batch, batch_id: int) -> None:
        by_sel = {}
        for sel, d_ in batch.select("selection", "issue_date_sgt").distinct().collect():
            by_sel.setdefault(sel, []).append(d_)
        for sel in ("parity", "latest"):
            if by_sel.get(sel):
                serve_sel(sorted(by_sel[sel]), sel, batch_id)

    def serve_sel(issues, sel: str, batch_id: int) -> None:
        """Áp mô hình cho các ngày phát hành `issues` với dự báo selection = sel. Bản song song (SHADOW) chỉ chạy parity."""
        t0 = time.time()
        fmax, omax = max_et(src["sf"]), max_et(src["s5"])
        if fmax is None or omax is None:
            return
        iss = spark.createDataFrame([(x,) for x in issues], "issue_date_sgt date")
        iss = (iss.withColumn("issue_time", F.to_timestamp("issue_date_sgt"))                          # 00:00Z = 08:00 SGT
               .withColumn("cutoff", F.col("issue_time") - F.expr(f"INTERVAL {OBS_CUTOFF_MIN} MINUTES"))
               .withColumn("last_end_sgt", F.to_timestamp("issue_date_sgt") + F.expr("INTERVAL 7 HOURS")))  # giờ SGT
        s5 = spark.read.format("delta").load(src["s5"]).select("station_id", "event_time")
        active = (s5.join(F.broadcast(iss.select("issue_date_sgt", "cutoff")),
                          (s5.event_time <= F.col("cutoff")) & (s5.event_time > F.col("cutoff") - F.expr(f"INTERVAL {ACTIVE_DAYS} DAYS")))
                  .select("station_id", "issue_date_sgt").distinct().withColumn("station_active", F.lit(True)))
        grid = (F.broadcast(stations).crossJoin(F.broadcast(iss))
                .join(active, ["station_id", "issue_date_sgt"], "left")
                .withColumn("station_active", F.coalesce("station_active", F.lit(False)))
                .crossJoin(spark.range(1, 8).select(F.col("id").cast("int").alias("lead_d")))
                .withColumn("target_day_sgt", F.expr("date_add(issue_date_sgt, lead_d)"))
                .where((F.to_utc_timestamp(F.to_timestamp(F.date_add("target_day_sgt", 1)), SGT) <= F.lit(fmax))
                       & (F.col("cutoff") <= F.lit(omax))))
        fd = (spark.read.format("delta").load(src["fd"])
              .where((F.col("selection") == sel) & F.col("is_complete") & F.col("issue_date_sgt").isin(issues))
              .join(F.broadcast(cellmap.select("model", "cell_id", "station_id")), ["model", "cell_id"])
              .groupBy("station_id", "issue_date_sgt", "lead_d")
              .pivot("model", MODELS).agg(F.max("rain_mm")))
        for m in MODELS:
            fd = fd.withColumnRenamed(m, f"fcst_{m}_mm")
        sh = spark.read.format("delta").load(src["sh"]).select("station_id", "hour_start_sgt", "rain_mm")
        hw = sh.join(F.broadcast(iss.select("issue_date_sgt", "last_end_sgt")),
                     (sh.hour_start_sgt >= F.col("last_end_sgt") - F.expr("INTERVAL 168 HOURS"))
                     & (sh.hour_start_sgt < F.col("last_end_sgt")))
        obs = hw.groupBy("station_id", "issue_date_sgt").agg(*[
            F.round(F.sum(F.when(F.col("hour_start_sgt") >= F.col("last_end_sgt") - F.expr(f"INTERVAL {h} HOURS"),
                                 F.col("rain_mm"))), 3).alias(f"obs_rain_{h}h") for h in (24, 72, 168)])
        x0 = (grid.join(fd, ["station_id", "issue_date_sgt", "lead_d"], "left")
              .join(obs, ["station_id", "issue_date_sgt"], "left")).cache()
        x = with_clim(x0, "target_day_sgt")
        lf = [F.log1p(F.col(f"fcst_{m}_mm")) for m in MODELS]
        n_models = sum(F.when(F.col(f"fcst_{m}_mm").isNotNull(), 1).otherwise(0) for m in MODELS)
        rowmean = sum(F.coalesce(c, F.lit(0.0)) for c in lf) / n_models           # NULL khi n_models = 0 (chia 0)
        mo = F.month("target_day_sgt") / F.lit(12.0) * F.lit(2 * math.pi)
        miss = F.when(F.col("obs_rain_24h").isNull() | F.col("obs_rain_72h").isNull() | F.col("obs_rain_168h").isNull(),
                      1.0).otherwise(0.0)
        feats = ([F.coalesce(c, rowmean) for c in lf] + [F.sin(mo), F.cos(mo)]
                 + [F.log1p(F.coalesce(F.col(f"obs_rain_{h}h"), F.lit(0.0))) for h in (24, 72, 168)] + [miss]
                 + [F.when(F.col("lead_d") == l, 1.0).otherwise(0.0) for l in LEADS])
        logit = lin(feats, model["logit_coef"], model["logit_intercept"])
        pl = lin(feats, model["ols_coef"], model["ols_intercept"])
        frac = sum(F.when(F.col(f"fcst_{m}_mm") >= 1, 1.0).otherwise(0.0) for m in MODELS) / n_models
        fmean = sum(F.coalesce(F.col(f"fcst_{m}_mm"), F.lit(0.0)) for m in MODELS) / n_models
        use_cal = (F.col("lead_d") <= max(LEADS)) & (F.col("n_models") > 0)
        shrink_p = F.when(F.col("n_models") > 0, SHRINK_W * frac + (1 - SHRINK_W) * F.col("p_clim")).otherwise(F.col("p_clim"))
        shrink_a = F.when(F.col("n_models") > 0, SHRINK_W * fmean + (1 - SHRINK_W) * F.col("pred_clim_mm")).otherwise(F.col("pred_clim_mm"))
        hp = heads_p(feats, model)
        # hạn 6–7 của CURRENT: logistic hạn xa (`far` trong model.json) khi có ≥ 1 mô hình; không có `far` → shrink như cũ
        pcc = F.least(F.greatest(F.col("p_clim"), F.lit(0.01)), F.lit(0.99))
        far_feats = ([F.log(pcc / (1 - pcc)), rowmean, frac, F.sin(mo), F.cos(mo)]
                     + [F.log1p(F.coalesce(F.col(f"obs_rain_{h}h"), F.lit(0.0))) for h in (24, 72, 168)] + [miss])
        if "far" in model:
            use_far = (F.col("lead_d") > max(LEADS)) & (F.col("n_models") > 0)
            p_far = 1.0 / (1.0 + F.exp(-lin(far_feats, model["far"]["logit_coef"], model["far"]["logit_intercept"], model["far"])))
        else:
            use_far, p_far = F.lit(False), F.lit(None).cast("double")
        cols_out = ["station_id", "station_name", "station_lat", "station_lon", "issue_time", "issue_date_sgt",
                    "target_day_sgt", "lead_d", "selection", "model_version", "method", "p_ge_1", "pred_mm",
                    "pred_median_mm", "p_clim", "pred_clim_mm", "confidence", "n_models", "station_active",
                    *[f"fcst_{m}_mm" for m in MODELS], "obs_rain_24h", "obs_rain_72h", "obs_rain_168h",
                    "created_time", "issue_month", *[f"p_ge_{t}" for t in THRESHOLDS]]
        out = (x.withColumn("n_models", n_models.cast("int"))
               .withColumn("_logit", logit).withColumn("_pl", pl)
               .withColumn("model_version", F.when(use_cal | use_far, F.lit(mv)).otherwise(F.lit(SHRINK_VERSION)))
               .withColumn("method", F.when(use_cal, F.lit(model["method"])).when(use_far, F.lit("cal-far"))
                           .otherwise(F.lit("raw-clim-shrink")))
               .withColumn("p_ge_1", F.when(use_cal, 1.0 / (1.0 + F.exp(-F.col("_logit")))).when(use_far, p_far)
                           .otherwise(shrink_p))
               .withColumn("pred_mm", F.when(use_cal, F.greatest(F.exp("_pl") * F.lit(model["smear"]) - 1.0, F.lit(0.0)))
                           .otherwise(shrink_a))
               .withColumn("pred_median_mm", F.when(use_cal, F.greatest(F.expm1("_pl"), F.lit(0.0))).otherwise(shrink_a))
               .withColumn("confidence", F.when(use_cal, F.lit("normal")).otherwise(F.lit("low")))
               .withColumn("selection", F.lit(sel)).withColumn("created_time", F.current_timestamp())
               .withColumn("issue_month", F.date_format("issue_date_sgt", "yyyy-MM")))
        for t in THRESHOLDS:
            out = out.withColumn(f"p_ge_{t}", F.when(use_cal, hp[t]))
        out = out.select(*cols_out)
        for m_, _ in (shadows if sel == "parity" else []):   # bản song song: hạn 1–5 (+ hạn 6–7 nếu có `far`)
            v = m_["model_version"]
            xs = with_clim(x0, "target_day_sgt", v).withColumn("n_models", n_models.cast("int")).where(use_cal)
            pl_s = lin(feats, m_["ols_coef"], m_["ols_intercept"], m_)
            hs = heads_p(feats, m_)
            for t in THRESHOLDS:
                xs = xs.withColumn(f"p_ge_{t}", hs[t])
            xs = (xs.withColumn("_pl", pl_s)
                  .withColumn("model_version", F.lit(v)).withColumn("method", F.lit(m_["method"]))
                  .withColumn("p_ge_1", 1.0 / (1.0 + F.exp(-lin(feats, m_["logit_coef"], m_["logit_intercept"], m_))))
                  .withColumn("pred_mm", F.greatest(F.exp("_pl") * F.lit(m_["smear"]) - 1.0, F.lit(0.0)))
                  .withColumn("pred_median_mm", F.greatest(F.expm1("_pl"), F.lit(0.0)))
                  .withColumn("confidence", F.lit("normal"))
                  .withColumn("selection", F.lit(sel)).withColumn("created_time", F.current_timestamp())
                  .withColumn("issue_month", F.date_format("issue_date_sgt", "yyyy-MM")))
            out = out.unionByName(xs.select(*cols_out))
            if "far" in m_:            # hạn 6–7: logistic hạn xa (rainfall.model.train_model fit_far) thay cho shrink cố định
                fm = m_["far"]
                xf = (with_clim(x0, "target_day_sgt", v).withColumn("n_models", n_models.cast("int"))
                      .where((F.col("lead_d") > max(LEADS)) & (F.col("n_models") > 0)))
                ff = far_feats
                xf = (xf.withColumn("model_version", F.lit(v)).withColumn("method", F.lit("cal-far"))
                      .withColumn("p_ge_1", 1.0 / (1.0 + F.exp(-lin(ff, fm["logit_coef"], fm["logit_intercept"], fm))))
                      .withColumn("pred_mm", shrink_a).withColumn("pred_median_mm", shrink_a)
                      .withColumn("confidence", F.lit("low"))
                      .withColumn("selection", F.lit(sel)).withColumn("created_time", F.current_timestamp())
                      .withColumn("issue_month", F.date_format("issue_date_sgt", "yyyy-MM")))
                for t in THRESHOLDS:
                    xf = xf.withColumn(f"p_ge_{t}", F.lit(None).cast("double"))
                out = out.unionByName(xf.select(*cols_out))
        before = DeltaTable.forPath(spark, paths["fo"]).history(1).select("version").first()[0]
        (DeltaTable.forPath(spark, paths["fo"]).alias("t")
         .merge(out.alias("s"), "t.station_id = s.station_id AND t.issue_time = s.issue_time AND t.lead_d = s.lead_d "
                                "AND t.model_version = s.model_version AND t.selection = s.selection AND t.issue_month = s.issue_month")
         .whenNotMatchedInsertAll().execute())
        h = DeltaTable.forPath(spark, paths["fo"]).history(1).select("version", "operationMetrics").first()
        n_new = int(h["operationMetrics"].get("numTargetRowsInserted", 0)) if h["version"] != before else 0
        x0.unpersist()
        stats["serve_batches"] += 1
        stats["forecasts_new"] += n_new
        print(f"[serve {batch_id} {sel}] {len(issues)} ngày phát hành bị chạm ({min(issues)} → {max(issues)}), "
              f"{n_new:,} dự báo mới, {time.time() - t0:.1f} s", flush=True)

    def catch_up(days_back: int = 3) -> None:
        """Bù ngày phát hành bị lỡ: serve() chỉ chạy khi gold.fcst_nwp_daily của ngày đó THAY ĐỔI, và bỏ qua khi quan
        trắc chưa tới giờ cắt (07:50 SGT). Lần chạy mô hình cuối dùng được cho bản tin ngày D thường đến tối D−1 — trước
        giờ cắt — nên ngày D không bao giờ được chạm lại (11/2026: latest kẹt ở 27/11). Mỗi chu kỳ: ngày phát hành
        trong `days_back` ngày qua có đầu vào đủ (is_complete) mà chưa có hàng của CURRENT ở forecast_out → serve lại
        (MERGE chỉ thêm hàng thiếu, chạy lại vô hại)."""
        lo = F.date_sub(F.current_date(), days_back)
        have = (spark.read.format("delta").load(paths["fo"])
                .where((F.col("issue_date_sgt") >= lo) & (F.col("model_version") == mv))
                .select("selection", "issue_date_sgt").distinct())
        want = (spark.read.format("delta").load(src["fd"])
                .where((F.col("issue_date_sgt") >= lo) & (F.col("issue_date_sgt") <= F.current_date()) & F.col("is_complete"))
                .select("selection", "issue_date_sgt").distinct())
        miss = want.join(have, ["selection", "issue_date_sgt"], "left_anti")
        if miss.limit(1).count():
            print("[serve bù] " + ", ".join(f"{r[0]} {r[1]}" for r in miss.orderBy("issue_date_sgt").collect()), flush=True)
            serve(miss, -2)

    serve.catch_up = catch_up
    return serve
