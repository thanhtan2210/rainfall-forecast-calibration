"""Dashboard Streamlit đọc bảng Delta của pipeline streaming (docs/operations/streaming_setup.md mục 11).

  (a) Bản đồ trạm Singapore: P(mưa ≥ 1 mm) của lần phát hành mới nhất (hoặc chọn) cho ngày mục tiêu 1–7 (thanh trượt
      "Thứ Năm 02/10 – hạn 1 ngày"); chấm cố định ~12 px, thang YlGnBu cố định 0–100 %; độ tin cậy normal = chấm đặc,
      low (hạn 6–7) = chấm rỗng — gold.forecast_out. Link trực tiếp: ?issue=YYYY-MM-DD&lead=N.
  (b) Mưa 5 phút mới nhất theo trạm — silver.obs_rain_5min (mốc mới nhất của từng trạm trong 2 ngày gần nhất có dữ liệu).
  (c) Kỹ năng cuộn 30 ngày theo hạn (BSS so với climatology, ROC AUC) — gold.skill_rolling.

  streamlit run archive/streamlit_dashboard/dashboard.py --server.port 8501 --server.address 0.0.0.0 --server.headless true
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

from rainfall.common.paths import ROOT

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


# Thang tuần tự YlGnBu (ColorBrewer, 9 lớp; an toàn với người mù màu): vàng nhạt (P = 0) → xanh dương đậm (P = 1),
# cố định 0–100 % cho mọi ngày (không co giãn theo dữ liệu).
YLGNBU = ["#ffffd9", "#edf8b1", "#c7e9b4", "#7fcdbb", "#41b6c4", "#1d91c0", "#225ea8", "#253494", "#081d58"]
_RGB = [tuple(int(h[k:k + 2], 16) for k in (1, 3, 5)) for h in YLGNBU]
WEEKDAY = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"]
LOW_LEADS = (6, 7)
# khung vừa các trạm Singapore (vĩ độ 1,19–1,44; kinh độ 103,62–104,04) + lề; zoom 10,15 vừa khi bản đồ rộng ≥ ~720 px, cao 560 px
MAP_VIEW = pdk.ViewState(latitude=1.317, longitude=103.83, zoom=10.15, min_zoom=9, max_zoom=15)
# Kích thước theo pixel (radius_units/line_width_units = "'pixels'", có nháy: pydeck coi chuỗi không nháy là biểu thức
# JS), nên chấm không đổi theo zoom. Chấm đặc: lõi màu bán kính 4,5 px + viền trắng 1 px + quầng xám 1 px → đường kính
# ~12 px; quầng xám giúp màu nhạt (P thấp) và viền trắng nổi trên nền bản đồ sáng.
DOT_R, HALO_R = 4.5, 6.0
HALO = [40, 40, 40, 150]


def color_p(p: float, alpha: int = 217) -> list[int]:
    """Màu YlGnBu nội suy tuyến tính theo P ∈ [0, 1]; alpha 217 ≈ độ mờ 0,85."""
    p = 0.0 if pd.isna(p) else min(max(float(p), 0.0), 1.0)
    x = p * (len(_RGB) - 1)
    k = min(int(x), len(_RGB) - 2)
    t = x - k
    return [round(a + (b - a) * t) for a, b in zip(_RGB[k], _RGB[k + 1])] + [alpha]


def day_label(d) -> str:
    return f"{WEEKDAY[d.weekday()]} {d:%d/%m}"


def legend_html() -> str:
    stops = ", ".join(f"{c} {100 * k / (len(YLGNBU) - 1):.1f}%" for k, c in enumerate(YLGNBU))
    ticks = "".join(f'<span style="position:absolute;left:{v}%;transform:translateX(-{v}%)">{v}%</span>'
                    for v in (0, 25, 50, 75, 100))
    return (f'<div style="max-width:420px;font-size:0.8rem;margin:0.2rem 0 0.6rem 0">'
            f'<div style="margin-bottom:2px">P(mưa ≥ 1 mm) — thang cố định</div>'
            f'<div style="height:12px;border-radius:2px;background:linear-gradient(to right, {stops})"></div>'
            f'<div style="position:relative;height:1.1rem">{ticks}</div>'
            f'<div style="margin-top:2px">● chấm đặc: độ tin cậy bình thường (hạn 1–5) &nbsp; ○ chấm rỗng: độ tin cậy thấp '
            f'(hạn 6–7)</div></div>')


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
                 "Dựng mô hình rồi chạy job áp mô hình (docs/operations/streaming_setup.md mục 11.1–11.2):")
        st.code("python -m rainfall.model.train_model\n"
                "docker compose exec -T -e SPARK_APP=/app/src/rainfall/streaming/streaming_serve_score.py spark /app/ops/spark-submit-obs-rain.sh "
                "--trigger available-now", language="bash")
    elif fo.empty:
        st.info("Chưa có gold.forecast_out — chạy rainfall.streaming.streaming_serve_score.")
    else:
        fo["issue_date_sgt"] = pd.to_datetime(fo["issue_date_sgt"]).dt.date
        issues = sorted(fo["issue_date_sgt"].unique(), reverse=True)
        qp = st.query_params                                   # ?issue=YYYY-MM-DD&lead=N (link chia sẻ, ảnh chụp)
        iq = next((k for k, d in enumerate(issues) if d.isoformat() == qp.get("issue")), 0)
        c1, c2 = st.columns([1, 2])
        issue = c1.selectbox("Ngày phát hành (08:00 SGT)", issues, index=iq,
                             format_func=lambda d: f"{day_label(d)}/{d:%Y}")
        lead_opts = list(range(1, 8))

        def lead_label(l: int) -> str:
            s_ = f"{day_label(issue + timedelta(days=l))} – hạn {l} ngày"
            return s_ + " (độ tin cậy thấp)" if l in LOW_LEADS else s_

        lq = int(qp.get("lead", 1)) if str(qp.get("lead", "1")).isdigit() and 1 <= int(qp.get("lead", 1)) <= 7 else 1
        lead = c2.select_slider("Ngày mục tiêu", options=lead_opts, value=lq, format_func=lead_label)
        show_inactive = st.checkbox("Hiện cả trạm không có số liệu 30 ngày trước ngày phát hành", value=False)
        cur = fo[(fo["issue_date_sgt"] == issue) & (fo["lead_d"] == lead)].copy()
        if not show_inactive and "station_active" in cur:
            cur = cur[cur["station_active"].fillna(True).astype(bool)]
        target = issue + timedelta(days=lead)
        if lead in LOW_LEADS:
            st.warning(f"Hạn {lead} ngày: **độ tin cậy thấp** — dự báo thô kéo về climatology (raw-clim-shrink), "
                       "chưa hiệu chỉnh; chấm vẽ rỗng.")
        if cur.empty:
            st.warning(f"Không có dự báo cho {lead_label(lead)}: dữ liệu dự báo chưa đủ tới ngày mục tiêu.")
        else:
            cur = cur.sort_values("created_time").groupby("station_id", as_index=False).last()   # phiên bản mới nhất
            low = cur["confidence"].ne("normal")
            cur["fill"] = cur["p_ge_1"].map(color_p)
            cur["p_txt"] = (100 * cur["p_ge_1"]).round(0).astype(int).astype(str) + "%"
            cur["mm_txt"] = cur["pred_mm"].round(1).astype(str)
            n50, pmean = int((cur["p_ge_1"] >= 0.5).sum()), cur["p_ge_1"].mean()
            st.markdown(f"**{day_label(target)}/{target:%Y}** · P(mưa ≥ 1 mm) trung bình toàn đảo **{pmean:.0%}** · "
                        f"**{n50}/{len(cur)}** trạm có P ≥ 50% · phát hành **08:00 SGT {day_label(issue)}/{issue:%Y}** "
                        f"(hạn {lead} ngày)")
            st.markdown(legend_html(), unsafe_allow_html=True)
            common = dict(get_position="[station_lon, station_lat]", radius_units="'pixels'", line_width_units="'pixels'")
            layers = [
                # độ tin cậy bình thường: quầng xám → chấm đặc màu theo P (độ mờ 0,85) với viền trắng 1 px
                pdk.Layer("ScatterplotLayer", cur[~low], id="p_normal_halo", filled=True, stroked=False,
                          get_fill_color=HALO, get_radius=HALO_R, **common),
                pdk.Layer("ScatterplotLayer", cur[~low], id="p_normal", filled=True, stroked=True, get_radius=DOT_R,
                          get_fill_color="fill", get_line_color=[255, 255, 255, 255], get_line_width=1,
                          pickable=True, auto_highlight=True, **common),
                # độ tin cậy thấp: vòng rỗng — viền 2,5 px mang màu theo P, kẹp giữa hai vòng xám mảnh, tâm để trống
                pdk.Layer("ScatterplotLayer", cur[low], id="p_low_halo", filled=False, stroked=True, get_radius=4.6,
                          get_line_color=HALO, get_line_width=4.4, **common),
                pdk.Layer("ScatterplotLayer", cur[low], id="p_low", filled=False, stroked=True, get_radius=4.6,
                          get_line_color="fill", get_line_width=2.4, pickable=True, auto_highlight=True, **common),
            ]
            st.pydeck_chart(pdk.Deck(layers=layers, initial_view_state=MAP_VIEW, map_provider="carto", map_style="light",
                                     tooltip={"text": "{station_id} {station_name}\nP(≥ 1 mm) {p_txt}\nkỳ vọng {mm_txt} mm\n"
                                                      "độ tin cậy {confidence}\n{model_version}"}),
                            height=560)
            st.caption("Mỗi chấm là một trạm đo NEA. Chấm đặc = cal-v1-pooled (hạn 1–5, độ tin cậy normal); chấm rỗng = "
                       "độ tin cậy low (hạn 6–7: dự báo thô kéo về climatology, hoặc không có mô hình nào). Rê chuột để xem "
                       "chi tiết.")
            st.dataframe(cur[["station_id", "station_name", "p_ge_1", "pred_mm", "pred_median_mm", "p_clim", "confidence",
                              "n_models", "model_version"]].sort_values("p_ge_1", ascending=False),
                         hide_index=True, width="stretch")

# ---------------- (b) ----------------------------------------------------------------------------------------------
with tab_b:
    s5_path = DELTA / "silver/obs_rain_5min"
    if not (s5_path / "_delta_log").exists():
        st.info("Chưa có silver.obs_rain_5min — chạy rainfall.streaming.streaming_obs_rain.")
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
        st.info("Chưa có gold.skill_rolling — chạy rainfall.streaming.streaming_serve_score.")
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
