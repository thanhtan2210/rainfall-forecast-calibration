"""Dashboard Streamlit đọc bảng Delta của pipeline streaming (docs/streaming_setup.md mục 11).

  (a) Bản đồ trạm Singapore: P(mưa ≥ 1 mm) của lần phát hành mới nhất (hoặc chọn) cho ngày 1–7 (thanh trượt), kèm độ tin
      cậy (normal: viền đậm; low: mờ) — gold.forecast_out.
  (b) Mưa 5 phút mới nhất theo trạm — silver.obs_rain_5min (mốc mới nhất của từng trạm trong 2 ngày gần nhất có dữ liệu).
  (c) Kỹ năng cuộn 30 ngày theo hạn (BSS so với climatology, ROC AUC) — gold.skill_rolling.

  streamlit run scripts/dashboard.py --server.port 8501 --server.address 0.0.0.0 --server.headless true
Đọc bằng thư viện `deltalake` (chỉ đọc), không cần Spark; nút "Tải lại" xóa cache (TTL 60 s).
"""
import os
from datetime import timedelta
from pathlib import Path

import altair as alt
import pandas as pd
import pydeck as pdk
import streamlit as st
from deltalake import DeltaTable

ROOT = Path(__file__).resolve().parents[1]
DELTA = Path(os.environ.get("DELTA_DIR", ROOT / "data/delta"))
CELLMAP = Path(os.environ.get("CELLMAP_DIR", ROOT / "data/gold/station_cell_map"))
MODELS = Path(os.environ.get("MODEL_DIR", ROOT / "models/cal-v1-pooled"))
SG_VIEW = pdk.ViewState(latitude=1.355, longitude=103.82, zoom=10.2)


@st.cache_data(ttl=60)
def read_delta(sub: str, columns: list[str] | None = None, filters=None) -> pd.DataFrame:
    path = DELTA / sub
    if not (path / "_delta_log").exists():
        return pd.DataFrame(columns=columns or [])
    return DeltaTable(str(path)).to_pandas(columns=columns, filters=filters)


@st.cache_data(ttl=600)
def stations() -> pd.DataFrame:
    df = pd.read_parquet(CELLMAP)
    return df.groupby("station_id", as_index=False)[["station_name", "station_lat", "station_lon"]].first()


def color_p(p: float) -> list[int]:
    """Trắng → xanh đậm theo P (0 → 1)."""
    p = 0.0 if pd.isna(p) else min(max(float(p), 0.0), 1.0)
    return [int(240 - 200 * p), int(245 - 150 * p), int(255 - 60 * p)]


st.set_page_config(page_title="Mưa Singapore — streaming", layout="wide")
st.title("Dự báo mưa đã hiệu chỉnh — Singapore")
if st.sidebar.button("Tải lại"):
    st.cache_data.clear()
st.sidebar.caption(f"Delta: `{DELTA}`")

tab_a, tab_b, tab_c = st.tabs(["(a) Bản đồ P(mưa ≥ 1 mm)", "(b) Mưa 5 phút mới nhất", "(c) Kỹ năng cuộn"])

# ---------------- (a) ----------------------------------------------------------------------------------------------
with tab_a:
    fo = read_delta("gold/forecast_out")
    if fo.empty and not (MODELS / "CURRENT").exists():
        st.error(f"Chưa có gold.forecast_out và không thấy mô hình `{MODELS / 'CURRENT'}` (models/ không nằm trong git). "
                 "Dựng mô hình rồi chạy job áp mô hình (docs/streaming_setup.md mục 11.1–11.2):")
        st.code("python scripts/train_model.py\n"
                "docker compose exec -T -e SPARK_APP=/app/streaming_serve_score.py spark /app/spark-submit-obs-rain.sh "
                "--trigger available-now", language="bash")
    elif fo.empty:
        st.info("Chưa có gold.forecast_out — chạy scripts/streaming_serve_score.py.")
    else:
        fo["issue_date_sgt"] = pd.to_datetime(fo["issue_date_sgt"]).dt.date
        issues = sorted(fo["issue_date_sgt"].unique(), reverse=True)
        c1, c2 = st.columns([1, 2])
        issue = c1.selectbox("Ngày phát hành (08:00 SGT)", issues, index=0, format_func=lambda d: d.isoformat())
        lead = c2.slider("Ngày dự báo (hạn, ngày sau ngày phát hành)", 1, 7, 1)
        show_inactive = st.checkbox("Hiện cả trạm không có số liệu 30 ngày trước ngày phát hành", value=False)
        cur = fo[(fo["issue_date_sgt"] == issue) & (fo["lead_d"] == lead)].copy()
        if not show_inactive and "station_active" in cur:
            cur = cur[cur["station_active"].fillna(True).astype(bool)]
        if cur.empty:
            st.warning("Không có dự báo cho hạn này (dữ liệu dự báo chưa đủ tới ngày mục tiêu).")
        else:
            cur = cur.sort_values("created_time").groupby("station_id", as_index=False).last()   # phiên bản mới nhất
            target = pd.to_datetime(cur["target_day_sgt"].iloc[0]).date()
            cur["fill"] = cur["p_ge_1"].map(color_p)
            cur["alpha"] = cur["confidence"].map({"normal": 230, "low": 110}).fillna(110)
            cur["fill"] = [f + [a] for f, a in zip(cur["fill"], cur["alpha"])]
            cur["line_w"] = cur["confidence"].map({"normal": 2, "low": 0}).fillna(0)
            cur["p_txt"] = (100 * cur["p_ge_1"]).round(0).astype(int).astype(str) + "%"
            cur["mm_txt"] = cur["pred_mm"].round(1).astype(str)
            conf = cur["confidence"].value_counts().to_dict()
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Ngày mục tiêu", target.isoformat())
            m2.metric("P trung bình", f"{cur['p_ge_1'].mean():.0%}")
            m3.metric("Số trạm", len(cur))
            m4.metric("Độ tin cậy", ", ".join(f"{k} {v}" for k, v in conf.items()))
            layer = pdk.Layer("ScatterplotLayer", cur, get_position="[station_lon, station_lat]", get_fill_color="fill",
                              get_line_color=[30, 30, 30, 200], get_line_width="line_w", line_width_units="pixels",
                              stroked=True, get_radius=650, pickable=True)
            text = pdk.Layer("TextLayer", cur, get_position="[station_lon, station_lat]", get_text="p_txt", get_size=11,
                             get_color=[20, 20, 20, 220], get_alignment_baseline="'bottom'", get_pixel_offset=[0, -10])
            st.pydeck_chart(pdk.Deck(layers=[layer, text], initial_view_state=SG_VIEW, map_style=None, tooltip={
                "text": "{station_id} {station_name}\nP(≥ 1 mm) {p_txt}\nkỳ vọng {mm_txt} mm\n"
                        "độ tin cậy {confidence}\n{model_version}"}))
            st.caption(f"Màu: P(mưa ≥ 1 mm) từ trắng (0) tới xanh đậm (1). Viền đậm = độ tin cậy normal (cal-v1-pooled, "
                       f"hạn 1–5); mờ, không viền = low (hạn 6–7: dự báo thô kéo về climatology). Phát hành "
                       f"{issue.isoformat()} 08:00 SGT, hạn {lead} ngày.")
            st.dataframe(cur[["station_id", "station_name", "p_ge_1", "pred_mm", "pred_median_mm", "p_clim", "confidence",
                              "n_models", "model_version"]].sort_values("p_ge_1", ascending=False),
                         hide_index=True, width="stretch")

# ---------------- (b) ----------------------------------------------------------------------------------------------
with tab_b:
    s5_path = DELTA / "silver/obs_rain_5min"
    if not (s5_path / "_delta_log").exists():
        st.info("Chưa có silver.obs_rain_5min — chạy scripts/streaming_obs_rain.py.")
    else:
        dt = DeltaTable(str(s5_path))
        parts = sorted({p["event_month"] for p in dt.partitions()})
        recent = read_delta("silver/obs_rain_5min", ["station_id", "event_time", "value_mm", "last_ingest_time"],
                            filters=[("event_month", "in", parts[-2:])])
        recent = recent[recent["event_time"] >= recent["event_time"].max() - timedelta(days=2)]
        last = recent.sort_values("event_time").groupby("station_id", as_index=False).last().merge(stations(), on="station_id",
                                                                                                   how="left")
        tmax = recent["event_time"].max()
        sgt = pd.Timestamp(tmax).tz_convert("Asia/Singapore") if pd.Timestamp(tmax).tzinfo else pd.Timestamp(tmax) + timedelta(hours=8)
        st.metric("Mốc 5 phút mới nhất (SGT)", sgt.strftime("%Y-%m-%d %H:%M"))
        lag = (pd.Timestamp(tmax) - last["event_time"]).dt.total_seconds() / 60
        last["stale"] = lag > 15
        last["fill"] = [([200, 200, 200, 120] if s else ([20, 90, 200, 230] if v > 0 else [120, 200, 120, 200]))
                        for s, v in zip(last["stale"], last["value_mm"].fillna(0))]
        last["radius"] = 300 + 400 * last["value_mm"].fillna(0).clip(upper=5)
        last["t_sgt"] = last["event_time"].map(lambda t: (pd.Timestamp(t).tz_convert("Asia/Singapore") if pd.Timestamp(t).tzinfo
                                                        else pd.Timestamp(t) + timedelta(hours=8)).strftime("%m-%d %H:%M"))
        st.pydeck_chart(pdk.Deck(layers=[pdk.Layer(
            "ScatterplotLayer", last.dropna(subset=["station_lat"]), get_position="[station_lon, station_lat]",
            get_fill_color="fill", get_radius="radius", pickable=True)], initial_view_state=SG_VIEW, map_style=None,
            tooltip={"text": "{station_id} {station_name}\n{value_mm} mm / 5 phút\nmốc {t_sgt} SGT"}))
        st.caption("Xanh dương: đang mưa (bán kính theo mm/5 phút); xanh lá: 0 mm; xám: mốc cuối cũ hơn 15 phút so với mốc mới nhất.")
        st.dataframe(last[["station_id", "station_name", "t_sgt", "value_mm", "stale"]].sort_values("value_mm", ascending=False),
                     hide_index=True, width="stretch")

# ---------------- (c) ----------------------------------------------------------------------------------------------
with tab_c:
    sk = read_delta("gold/skill_rolling")
    if sk.empty:
        st.info("Chưa có gold.skill_rolling — chạy scripts/streaming_serve_score.py.")
    else:
        sk["window_end"] = pd.to_datetime(sk["window_end"])
        srcs = sorted(sk["source"].unique(), key=lambda s: (s.startswith("raw_"), s))
        c1, c2, c3 = st.columns([2, 1, 1])
        src = c1.selectbox("Nguồn", srcs, index=0)
        metric = c2.radio("Chỉ số", ["bss", "auc"], format_func=lambda m: {"bss": "BSS (so climatology)", "auc": "ROC AUC"}[m])
        min_n = c3.number_input("n tối thiểu / cửa sổ", 0, 5000, 200, step=50)
        cur = sk[(sk["source"] == src) & (sk["n"] >= min_n)].dropna(subset=[metric])
        if cur.empty:
            st.warning("Không có cửa sổ nào đủ mẫu.")
        else:
            ch = (alt.Chart(cur).mark_line(point=True)
                  .encode(x=alt.X("window_end:T", title="Cuối cửa sổ 30 ngày (ngày mục tiêu)"),
                          y=alt.Y(f"{metric}:Q", title=metric.upper()),
                          color=alt.Color("lead_d:O", title="Hạn (ngày)"),
                          tooltip=["window_end:T", "lead_d:O", alt.Tooltip(f"{metric}:Q", format=".3f"), "n:Q"]))
            rule = alt.Chart(pd.DataFrame({"y": [0.0 if metric == "bss" else 0.5]})).mark_rule(strokeDash=[4, 4]).encode(y="y:Q")
            st.altair_chart(ch + rule, width="stretch")
            lastw = cur[cur["window_end"] == cur["window_end"].max()].sort_values("lead_d")
            st.caption(f"Cửa sổ 30 ngày mới nhất ({lastw['window_end'].max():%Y-%m-%d}); đường đứt: "
                       f"{'BSS = 0 (bằng climatology)' if metric == 'bss' else 'AUC = 0,5 (ngẫu nhiên)'}. "
                       "Cửa sổ đầu tháng có ít ngày nên dao động lớn.")
            st.dataframe(lastw[["lead_d", "n", "n_pos", "brier", "brier_clim", "bss", "auc", "mae"]], hide_index=True,
                         width="stretch")
