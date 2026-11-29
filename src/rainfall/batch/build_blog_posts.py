"""Sinh bài viết tự động cho blog của web (bảng blog.post, sql/blog.sql) từ số liệu trong Postgres `rainfall`.

Ba loại, song ngữ Việt / Anh, viết theo khuôn mẫu (không dùng mô hình ngôn ngữ):
  weekly   tổng kết tuần (thứ Hai → Chủ nhật, giờ SGT): tổng mưa toàn đảo so với cùng kỳ các năm, ngày mưa nhiều nhất,
           5 trạm mưa nhiều nhất, dự báo hạn 1 ngày của bản chính (CURRENT, latest) đúng đến đâu
  monthly  tổng kết tháng: tổng mưa so với cùng tháng các năm (xếp hạng), số ngày mưa, ngày mưa lớn nhất, đợt khô dài nhất
  event    ngày mưa lớn diện rộng (cảnh báo mưa lớn ở ≥ --event-stations trạm): diễn biến theo giờ, trạm mưa nhiều nhất
  outlook  nhận định dự báo hằng ngày (kiểu Area Forecast Discussion của NWS) cho lần phát hành mới nhất của bản chính:
           7 ngày tới so với khí hậu, vùng nào nhiều khả năng mưa nhất, các mô hình thô chênh nhau bao nhiêu, hôm qua
           dự báo đúng đến đâu. Cron riêng sau mốc phát hành 08:00 SGT (--only outlook).

Nguồn: serving.history_island_day (trung bình toàn đảo theo ngày, từ 2016), serving.history_station_month,
serving.obs_daily, serving.obs_hourly (90 ngày), serving.alert, serving.score, serving.dim_station, serving.model_registry.
Chỉ sinh bài cho khoảng đã đủ số liệu (ngày cuối có trong history_island_day). Ghi bằng upsert theo slug; bài đã sửa tay
(edited = true, trình soạn /admin/posts) không bị ghi đè. Chạy lại được.

Kết nối: RF_PG_DSN (rf_writer). Cron hằng ngày sau build_history_stats (ops/remote.sh install-schedule).

  python -m rainfall.batch.build_blog_posts [--weeks 8] [--months 6] [--since 2026-08-01] [--event-stations 10] [--dry-run]
  python -m rainfall.batch.build_blog_posts --only outlook
"""
import argparse
import json
import os
import sys
from datetime import date, datetime, time, timedelta, timezone

import psycopg

SGT = timezone(timedelta(hours=8))
MONTH_EN = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def num(x: float, lang: str, d: int = 1) -> str:
    s = f"{x:,.{d}f}"
    return s.replace(",", "\0").replace(".", ",").replace("\0", ".") if lang == "vi" else s


def pct(x: float, lang: str) -> str:
    return f"{num(abs(x) * 100, lang, 0)} %" if lang == "vi" else f"{abs(x) * 100:.0f}%"


def dmy(d: date, lang: str) -> str:
    return f"{d.day}/{d.month}/{d.year}" if lang == "vi" else f"{d.day} {MONTH_EN[d.month - 1][:3]} {d.year}"


def dm(d: date, lang: str) -> str:
    return f"{d.day}/{d.month}" if lang == "vi" else f"{d.day} {MONTH_EN[d.month - 1][:3]}"


def chance_word(p: float, lang: str) -> str:
    """Xác suất bằng lời thường (cùng ngưỡng với web/lib/narrative.ts chanceWord)."""
    i = 0 if p < 0.2 else 1 if p < 0.4 else 2 if p < 0.7 else 3
    return (["ít khả năng", "có thể", "khá chắc", "gần như chắc chắn"] if lang == "vi"
            else ["unlikely", "possible", "likely", "very likely"])[i]


def vs_normal(ratio: float | None, lang: str) -> str:
    """"nhiều mưa hơn / ít mưa hơn / gần như mọi năm" — không kèm số."""
    if ratio is None:
        return ""
    k = "near" if abs(ratio - 1) < 0.1 else "wet" if ratio > 1 else "dry"
    return {"vi": {"near": "gần như mọi năm", "wet": "nhiều mưa hơn mọi năm", "dry": "ít mưa hơn mọi năm"},
            "en": {"near": "about normal", "wet": "wetter than usual", "dry": "drier than usual"}}[lang][k]


def rank_text(rank: int, total: int, lang: str) -> str:
    if rank == 1:
        return f"Ẩm nhất trong {total} năm" if lang == "vi" else f"The wettest in {total} years"
    if rank == total:
        return f"Khô nhất trong {total} năm" if lang == "vi" else f"The driest in {total} years"
    return f"Đứng thứ {rank}/{total} năm, xếp từ nhiều mưa đến ít mưa" if lang == "vi" else f"Ranked {rank} of {total} years, wettest first"


def compare(ratio: float | None, lang: str) -> str:
    if ratio is None:
        return ""
    if abs(ratio - 1) < 0.05:
        return "xấp xỉ trung bình" if lang == "vi" else "close to normal"
    if lang == "vi":
        return f"{'nhiều' if ratio > 1 else 'ít'} hơn {pct(ratio - 1, lang)} so với trung bình"
    return f"{pct(ratio - 1, lang)} {'wetter' if ratio > 1 else 'drier'} than normal"


def published(d: date) -> datetime:
    """08:00 SGT của ngày d."""
    return datetime.combine(d, time(8), SGT)


# ---------- truy vấn


def island_days(cur, start: date, end: date) -> dict[date, dict]:
    cur.execute("SELECT day_sgt, mean_mm, wet_frac, max_mm, max_station FROM serving.history_island_day "
                "WHERE day_sgt BETWEEN %s AND %s AND n_stations >= 20", (start, end))
    return {r[0]: {"mm": r[1], "wet": r[2], "max_mm": r[3], "max_station": r[4]} for r in cur.fetchall()}


def names(cur) -> dict[str, str]:
    cur.execute("SELECT station_id, station_name FROM serving.dim_station")
    return dict(cur.fetchall())


def same_period_years(cur, start: date, end: date, years_back: int = 12) -> list[tuple[int, float]]:
    """Tổng mưa toàn đảo cùng khoảng ngày (cùng ngày / tháng) các năm trước, chỉ năm có đủ ≥ 90 % số ngày."""
    out = []
    n = (end - start).days + 1
    for k in range(1, years_back + 1):
        try:
            s, e = start.replace(year=start.year - k), end.replace(year=end.year - k)
        except ValueError:  # 29/2
            continue
        cur.execute("SELECT count(*), sum(mean_mm) FROM serving.history_island_day WHERE day_sgt BETWEEN %s AND %s AND n_stations >= 20", (s, e))
        c, sm = cur.fetchone()
        if c >= 0.9 * n:
            out.append((s.year, sm * n / c))
    return out


def top_stations(cur, start: date, end: date, nm: dict, k: int = 5) -> list[dict]:
    cur.execute("""SELECT station_id, sum(rain_mm) AS mm FROM serving.obs_daily
                   WHERE day_sgt BETWEEN %s AND %s AND is_label_valid GROUP BY 1
                   HAVING count(*) >= %s ORDER BY mm DESC LIMIT %s""", (start, end, max(1, int(0.8 * ((end - start).days + 1))), k))
    return [{"id": s, "name": nm.get(s, s), "mm": round(mm, 1)} for s, mm in cur.fetchall()]


def forecast_check(cur, start: date, end: date) -> dict | None:
    """Bản chính (CURRENT, latest), hạn 1 ngày, ngưỡng 1 mm: BSS, tỷ lệ trạm-ngày mưa thật, xác suất trung bình."""
    cur.execute("""SELECT count(*), 1 - sum(brier) / nullif(sum(brier_clim), 0), avg(y_ge_1), avg(p_ge_1)
                   FROM serving.score WHERE lead_d = 1 AND target_day_sgt BETWEEN %s AND %s
                     AND source = (SELECT model_version || '_latest' FROM serving.model_registry WHERE role = 'current')""", (start, end))
    n, bss, freq, p = cur.fetchone()
    return None if not n or bss is None else {"n": n, "bss": round(bss, 3), "freq": round(freq, 3), "p": round(p, 3)}


# ---------- bài


def weekly(cur, monday: date, nm: dict) -> dict | None:
    sunday = monday + timedelta(days=6)
    days = island_days(cur, monday, sunday)
    if len(days) < 7:
        return None
    total = sum(d["mm"] for d in days.values())
    clim = same_period_years(cur, monday, sunday)
    avg = sum(v for _, v in clim) / len(clim) if clim else None
    ratio = total / avg if avg else None
    wet = sum(1 for d in days.values() if d["mm"] >= 1)
    wd = max(days, key=lambda d: days[d]["mm"])
    top = top_stations(cur, monday, sunday, nm)
    fc = forecast_check(cur, monday, sunday)
    rng = {"vi": f"{dm(monday, 'vi')}–{dmy(sunday, 'vi')}", "en": f"{dm(monday, 'en')} – {dmy(sunday, 'en')}"}
    post = {"slug": f"week-{monday.isoformat()}", "kind": "weekly", "tags": ["weekly"], "published_at": published(sunday + timedelta(days=1)),
            "data": {"daily": [{"day": d.isoformat(), "mm": round(days[d]["mm"], 2)} for d in sorted(days)],
                     "top": top, "total": round(total, 1), "avg": round(avg, 1) if avg else None, "n_years": len(clim), "forecast": fc}}
    for lang in ("vi", "en"):
        cmp_ = compare(ratio, lang)
        wmax = days[wd]
        if lang == "vi":
            title = f"Tuần {rng['vi']}: {num(total, lang)} mm mưa" + (f", {cmp_}" if cmp_ else "")
            summary = (f"Tuần này {vs_normal(ratio, lang) + ', với' if ratio else 'có'} {num(total, lang)} mm mưa, {wet}/7 ngày có mưa. "
                       f"Mưa nhiều nhất ngày {dm(wd, lang)} ({num(wmax['mm'], lang)} mm trung bình cả đảo).")
            body = [f"Trong tuần từ {rng['vi']}, lượng mưa trung bình của các trạm đo NEA là **{num(total, lang)} mm**"
                    + (f", {cmp_} cùng kỳ {len(clim)} năm trước ({num(avg, lang)} mm)." if avg else ".")]
            body.append(f"- **{wet}/7 ngày** có mưa trung bình toàn đảo từ 1 mm trở lên.")
            body.append(f"- Ngày mưa nhiều nhất: **{dm(wd, lang)}**, trung bình {num(wmax['mm'], lang)} mm; trạm mưa nhiều nhất hôm đó "
                        f"là {nm.get(wmax['max_station'], wmax['max_station'])} với {num(wmax['max_mm'], lang)} mm.")
            if top:
                body.append("\n### Trạm mưa nhiều nhất trong tuần\n")
                body += [f"{i + 1}. {s['name']}: {num(s['mm'], lang)} mm" for i, s in enumerate(top)]
            if fc:
                body.append("\n### Dự báo tuần này đúng đến đâu?\n")
                body.append(f"Dự báo trước 1 ngày cho khả năng có mưa trung bình **{pct(fc['p'], lang)}**; thực tế "
                            f"**{pct(fc['freq'], lang)}** số lần đo (trạm × ngày) có mưa từ 1 mm. Nhìn chung dự báo "
                            f"**{'tốt hơn' if fc['bss'] > 0 else 'kém hơn'}** cách đoán đơn giản theo mọi năm "
                            f"(điểm kỹ năng {num(fc['bss'], lang, 2)}, trên 0 là có ích; {fc['n']} lượt chấm).")
        else:
            title = f"Week of {rng['en']}: {num(total, lang)} mm of rain" + (f", {cmp_}" if cmp_ else "")
            summary = (f"This week brought {num(total, lang)} mm of rain{', ' + vs_normal(ratio, lang) if ratio else ''}, "
                       f"with rain on {wet} of 7 days. The wettest day was {dm(wd, lang)} ({num(wmax['mm'], lang)} mm island average).")
            body = [f"Over the week of {rng['en']}, NEA stations averaged **{num(total, lang)} mm** of rain"
                    + (f", {cmp_} for the same dates over the past {len(clim)} years ({num(avg, lang)} mm)." if avg else ".")]
            body.append(f"- **{wet} of 7 days** had an island-wide average of at least 1 mm.")
            body.append(f"- Wettest day: **{dm(wd, lang)}**, averaging {num(wmax['mm'], lang)} mm; the wettest station that day was "
                        f"{nm.get(wmax['max_station'], wmax['max_station'])} with {num(wmax['max_mm'], lang)} mm.")
            if top:
                body.append("\n### Wettest stations this week\n")
                body += [f"{i + 1}. {s['name']}: {num(s['mm'], lang)} mm" for i, s in enumerate(top)]
            if fc:
                body.append("\n### How did the forecast do?\n")
                body.append(f"One day ahead, the forecast gave an average chance of rain of **{pct(fc['p'], lang)}**; in the end "
                            f"**{pct(fc['freq'], lang)}** of readings (station × day) had at least 1 mm. Overall the forecast did "
                            f"**{'better' if fc['bss'] > 0 else 'worse'}** than simply guessing from past years "
                            f"(skill score {num(fc['bss'], lang, 2)}; above 0 means useful; {fc['n']} scores).")
        post[f"title_{lang}"], post[f"summary_{lang}"], post[f"body_{lang}"] = title, summary, "\n".join(body)
    return post


def monthly(cur, first: date, nm: dict) -> dict | None:
    last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    days = island_days(cur, first, last)
    n = (last - first).days + 1
    if len(days) < 0.9 * n or max(days, default=first) < last:
        return None
    total = sum(d["mm"] for d in days.values()) * n / len(days)
    clim = same_period_years(cur, first, last)
    avg = sum(v for _, v in clim) / len(clim) if clim else None
    ratio = total / avg if avg else None
    rank = 1 + sum(1 for _, v in clim if v > total)
    wet = sum(1 for d in days.values() if d["mm"] >= 1)
    wd = max(days, key=lambda d: days[d]["mm"])
    run = best = 0
    best_end = first
    for d in sorted(days):
        run = run + 1 if days[d]["mm"] < 1 else 0
        if run > best:
            best, best_end = run, d
    top = top_stations(cur, first, last, nm)
    mname = {"vi": f"tháng {first.month}/{first.year}", "en": f"{MONTH_EN[first.month - 1]} {first.year}"}
    post = {"slug": f"month-{first:%Y-%m}", "kind": "monthly", "tags": ["monthly"], "published_at": published(last + timedelta(days=1)),
            "data": {"daily": [{"day": d.isoformat(), "mm": round(days[d]["mm"], 2)} for d in sorted(days)],
                     "years": sorted([{"year": y, "mm": round(v, 1)} for y, v in clim] + [{"year": first.year, "mm": round(total, 1)}], key=lambda x: x["year"]),
                     "top": top, "total": round(total, 1), "avg": round(avg, 1) if avg else None, "rank": rank, "n_years": len(clim) + 1}}
    for lang in ("vi", "en"):
        cmp_ = compare(ratio, lang)
        if lang == "vi":
            title = f"Mưa {mname['vi']}: {num(total, lang, 0)} mm" + (f", {cmp_}" if cmp_ else "")
            summary = (f"{mname['vi'].capitalize()} {vs_normal(ratio, lang) + ', với' if ratio else 'có'} {num(total, lang, 0)} mm mưa. "
                       f"{rank_text(rank, len(clim) + 1, lang)}. {wet} ngày có mưa, đợt khô dài nhất {best} ngày.")
            body = [f"Trong {mname['vi']}, lượng mưa trung bình của các trạm đo NEA là **{num(total, lang, 0)} mm**"
                    + (f", {cmp_} cùng tháng {len(clim)} năm trước ({num(avg, lang, 0)} mm)." if avg else ".")
                    + f" Tháng này xếp **thứ {rank}/{len(clim) + 1}** từ nhiều mưa nhất đến ít mưa nhất."]
            body.append(f"- **{wet}/{n} ngày** có mưa trung bình toàn đảo từ 1 mm trở lên.")
            body.append(f"- Ngày mưa nhiều nhất: **{dm(wd, lang)}**, trung bình {num(days[wd]['mm'], lang)} mm "
                        f"(trạm {nm.get(days[wd]['max_station'], days[wd]['max_station'])}: {num(days[wd]['max_mm'], lang)} mm).")
            if best:
                body.append(f"- Đợt khô dài nhất: **{best} ngày** liên tiếp dưới 1 mm, kết thúc ngày {dm(best_end, lang)}.")
            if top:
                body.append("\n### Trạm mưa nhiều nhất trong tháng\n")
                body += [f"{i + 1}. {s['name']}: {num(s['mm'], lang)} mm" for i, s in enumerate(top)]
        else:
            title = f"{mname['en']} rainfall: {num(total, lang, 0)} mm" + (f", {cmp_}" if cmp_ else "")
            summary = (f"{mname['en']} brought {num(total, lang, 0)} mm of rain{', ' + vs_normal(ratio, lang) if ratio else ''}. "
                       f"{rank_text(rank, len(clim) + 1, lang)}. Rain fell on {wet} days; the longest dry spell lasted {best} days.")
            body = [f"In {mname['en']}, NEA stations averaged **{num(total, lang, 0)} mm** of rain"
                    + (f", {cmp_} for the same month over the past {len(clim)} years ({num(avg, lang, 0)} mm)." if avg else ".")
                    + f" That ranks **{rank} of {len(clim) + 1}** from wettest to driest."]
            body.append(f"- **{wet} of {n} days** had an island-wide average of at least 1 mm.")
            body.append(f"- Wettest day: **{dm(wd, lang)}**, averaging {num(days[wd]['mm'], lang)} mm "
                        f"({nm.get(days[wd]['max_station'], days[wd]['max_station'])}: {num(days[wd]['max_mm'], lang)} mm).")
            if best:
                body.append(f"- Longest dry spell: **{best} days** in a row below 1 mm, ending {dm(best_end, lang)}.")
            if top:
                body.append("\n### Wettest stations this month\n")
                body += [f"{i + 1}. {s['name']}: {num(s['mm'], lang)} mm" for i, s in enumerate(top)]
        post[f"title_{lang}"], post[f"summary_{lang}"], post[f"body_{lang}"] = title, summary, "\n".join(body)
    return post


def events(cur, since: date, until: date, min_stations: int, nm: dict) -> list[dict]:
    cur.execute("""SELECT (event_time AT TIME ZONE 'Asia/Singapore')::date AS d, count(DISTINCT station_id),
                          min(event_time), max(event_time)
                   FROM serving.alert WHERE level = 'heavy' GROUP BY 1 HAVING count(DISTINCT station_id) >= %s
                     AND (event_time AT TIME ZONE 'Asia/Singapore')::date BETWEEN %s AND %s ORDER BY 1""",
                (min_stations, since, until))
    out = []
    for d, n_st, t0, t1 in cur.fetchall():
        cur.execute("""SELECT DISTINCT ON (a.station_id) a.station_id, a.rain_mm, a.window_min, a.event_time
                       FROM serving.alert a WHERE level = 'heavy' AND (event_time AT TIME ZONE 'Asia/Singapore')::date = %s
                       ORDER BY a.station_id, a.rain_mm / a.window_min DESC""", (d,))
        peaks = sorted(cur.fetchall(), key=lambda r: -r[1] / r[2])
        cur.execute("""SELECT d.station_id, d.rain_mm, s.lat, s.lon FROM serving.obs_daily d JOIN serving.dim_station s USING (station_id)
                       WHERE d.day_sgt = %s AND d.rain_mm IS NOT NULL ORDER BY d.rain_mm DESC""", (d,))
        daily = cur.fetchall()
        cur.execute("""SELECT hour_start_sgt, avg(rain_mm) FROM serving.obs_hourly WHERE hour_date_sgt = %s
                       GROUP BY 1 HAVING count(*) >= 20 ORDER BY 1""", (d,))
        hourly = cur.fetchall()
        isl = island_days(cur, d, d).get(d)
        mean = isl["mm"] if isl else (sum(r[1] for r in daily) / len(daily) if daily else 0)
        peak_h = max(hourly, key=lambda r: r[1]) if hourly else None
        p0 = peaks[0]
        t0s, t1s = t0.astimezone(SGT), t1.astimezone(SGT)
        post = {"slug": f"heavy-rain-{d.isoformat()}", "kind": "event", "tags": ["event"], "published_at": published(d + timedelta(days=1)),
                "data": {"hourly": [{"h": h.isoformat(), "mm": round(v, 2)} for h, v in hourly],
                         "stations": [{"id": s, "name": nm.get(s, s), "mm": round(mm, 1), "lat": la, "lon": lo} for s, mm, la, lo in daily],
                         "n_alert": n_st, "mean": round(mean, 1)}}
        top = daily[:5]
        for lang in ("vi", "en"):
            when = f"{t0s:%H:%M}–{t1s:%H:%M}"
            if lang == "vi":
                title = f"Mưa lớn diện rộng ngày {dmy(d, lang)}: cảnh báo ở {n_st} trạm"
                summary = (f"Mưa to ở {n_st} trạm trong khoảng {when}. Nơi mưa nhiều nhất là {nm.get(top[0][0], top[0][0])} "
                           f"với {num(top[0][1], lang)} mm; trung bình cả đảo {num(mean, lang)} mm." if top else "")
                body = [f"Ngày **{dmy(d, lang)}**, mưa lớn vượt ngưỡng cảnh báo ở **{n_st} trạm**, từ {t0s:%H:%M} đến {t1s:%H:%M} (giờ Singapore). "
                        f"Lượng mưa trung bình cả ngày của các trạm là **{num(mean, lang)} mm**."]
                if peak_h:
                    body.append(f"- Giờ mưa to nhất toàn đảo: **{peak_h[0]:%H:00}**, trung bình {num(peak_h[1], lang)} mm trong giờ đó.")
                body.append(f"- Cường độ cao nhất: **{num(p0[1], lang)} mm trong {p0[2]} phút** tại {nm.get(p0[0], p0[0])} "
                            f"lúc {p0[3].astimezone(SGT):%H:%M}.")
                if top:
                    body.append("\n### Trạm mưa nhiều nhất trong ngày\n")
                    body += [f"{i + 1}. {nm.get(s, s)}: {num(mm, lang)} mm" for i, (s, mm, _, _) in enumerate(top)]
            else:
                title = f"Widespread heavy rain on {dmy(d, lang)}: alerts at {n_st} stations"
                summary = (f"Heavy rain hit {n_st} stations between {when}. The wettest spot was {nm.get(top[0][0], top[0][0])} "
                           f"with {num(top[0][1], lang)} mm; the island averaged {num(mean, lang)} mm." if top else "")
                body = [f"On **{dmy(d, lang)}**, heavy rain crossed the alert threshold at **{n_st} stations** between {t0s:%H:%M} "
                        f"and {t1s:%H:%M} (Singapore time). Stations averaged **{num(mean, lang)} mm** over the day."]
                if peak_h:
                    body.append(f"- Wettest hour island-wide: **{peak_h[0]:%H:00}**, averaging {num(peak_h[1], lang)} mm in that hour.")
                body.append(f"- Highest intensity: **{num(p0[1], lang)} mm in {p0[2]} minutes** at {nm.get(p0[0], p0[0])} "
                            f"at {p0[3].astimezone(SGT):%H:%M}.")
                if top:
                    body.append("\n### Wettest stations of the day\n")
                    body += [f"{i + 1}. {nm.get(s, s)}: {num(mm, lang)} mm" for i, (s, mm, _, _) in enumerate(top)]
            post[f"title_{lang}"], post[f"summary_{lang}"], post[f"body_{lang}"] = title, summary, "\n".join(body)
        out.append(post)
    return out


# ---------- nhận định dự báo hằng ngày

MODELS = {"ecmwf_ifs025": "ECMWF", "gfs_seamless": "GFS", "gem_global": "GEM", "jma_seamless": "JMA", "ecmwf_aifs025_single": "AIFS"}
# tâm vùng dự báo 24 giờ của NEA (như rainfall.common.nea_forecast.REGION_CENTROIDS)
REGIONS = {"west": (1.35735, 103.7), "east": (1.35735, 103.94), "central": (1.35735, 103.82), "south": (1.29587, 103.82),
           "north": (1.41803, 103.82)}
REGION_NAME = {"vi": {"west": "phía Tây", "east": "phía Đông", "central": "khu trung tâm", "south": "phía Nam", "north": "phía Bắc"},
               "en": {"west": "the west", "east": "the east", "central": "the central area", "south": "the south", "north": "the north"}}
CAT = {"vi": {"heavy": "mưa to, có thể giông", "likelyMod": "nhiều khả năng mưa vừa", "likely": "nhiều khả năng mưa",
              "chance": "có thể mưa rào", "slight": "ít khả năng mưa", "dry": "khô ráo"},
       "en": {"heavy": "heavy rain, storms possible", "likelyMod": "moderate rain likely", "likely": "rain likely",
              "chance": "chance of showers", "slight": "slight chance of rain", "dry": "dry"}}
WEEKDAY = {"vi": ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ nhật"],
           "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]}
TXT = {
    "vi": {
        "title": "Nhận định dự báo {issue}: {day} {cat}",
        "sum_day": "{day}: {cat} (khả năng mưa {p1}).",
        "sum_week": "Trong 5 ngày tới, dễ mưa nhất là {wday} ({wp}), ít mưa nhất là {dday} ({dp}).",
        "sum_heavy": "Có thể có mưa to (trên 25 mm, dễ đọng nước) vào {days}.",
        "sum_noheavy": "Chưa thấy dấu hiệu mưa to.",
        "sum_region": "Đáng chú ý: mưa to có thể xảy ra ở đâu đó {where}.",
        "sum_flat": "Khả năng mưa các ngày gần như nhau, khoảng {p}.",
        "h_sum": "## Chi tiết\n",
        "lead": "Bản tin lúc 08:00 ngày {issue}. {day}: **{cat}**. Khả năng có mưa (từ 1 mm) trung bình ở các trạm là **{p1}**, "
                "tức là **{word}**; {frac} có khả năng mưa từ 50 % trở lên{p10}.",
        "p10": ". Khả năng mưa vừa trở lên (trên 10 mm, đủ ướt đường) là {p10}",
        "vs": {"above": "Mức này **cao hơn** mọi năm vào thời điểm này ({clim}).",
               "near": "Mức này **gần như** mọi năm vào thời điểm này ({clim}).",
               "below": "Mức này **thấp hơn** mọi năm vào thời điểm này ({clim})."},
        "region": "\n## Theo vùng\n\nDễ mưa nhất ở **{hi}** ({hp}), ít mưa nhất ở {lo} ({lp}).",
        "raw": "\n## Các mô hình thời tiết nói gì\n\nNăm mô hình máy tính của các trung tâm thời tiết lớn dự báo lượng mưa trung bình "
               "từ {lo} mm ({lom}) đến {hi} mm ({him}). ",
        "agree": "Các mô hình **khá đồng ý với nhau**, nên dự báo đáng tin hơn.",
        "disagree": "Các mô hình **chênh nhau khá nhiều**, nên đừng quá tin vào con số lượng mưa.",
        "h_week": "\n## 7 ngày tới\n",
        "table": "| Ngày | Khả năng mưa | Mưa vừa (> 10 mm) | Mọi năm | Nhận định |\n|---|---|---|---|---|",
        "low": " (khó đoán trước)",
        "check": "\n## Hôm qua dự báo đúng đến đâu?\n\nDự báo cho {day} cho khả năng mưa trung bình **{p}**; thực tế **{obs}** số trạm "
                 "có mưa từ 1 mm ({n} trạm có đủ số liệu). {verdict}",
        "close": "Dự báo khá sát.", "over": "Dự báo hơi cao so với thực tế.", "under": "Thực tế mưa nhiều hơn dự báo.",
    },
    "en": {
        "title": "Forecast discussion {issue}: {day}, {cat}",
        "sum_day": "{day}: {cat} ({p1} chance of rain).",
        "sum_week": "Over the next 5 days, rain is most likely on {wday} ({wp}) and least likely on {dday} ({dp}).",
        "sum_heavy": "Heavy rain (over 25 mm, possible flooding) could fall on {days}.",
        "sum_noheavy": "No sign of heavy rain so far.",
        "sum_region": "Worth watching: heavy rain is possible somewhere in {where}.",
        "sum_flat": "The chance of rain is about the same every day, around {p}.",
        "h_sum": "## Details\n",
        "lead": "Issued 08:00 on {issue}. {day}: **{cat}**. The average chance of rain (at least 1 mm) across stations is **{p1}**, "
                "which is **{word}**; {frac} at 50% or more{p10}.",
        "p10": ". The chance of moderate rain or more (over 10 mm, enough to wet the roads) is {p10}",
        "vs": {"above": "That is **higher than** usual for this time of year ({clim}).",
               "near": "That is **about** usual for this time of year ({clim}).",
               "below": "That is **lower than** usual for this time of year ({clim})."},
        "region": "\n## By region\n\nRain is most likely in **{hi}** ({hp}) and least likely in {lo} ({lp}).",
        "raw": "\n## What the weather models say\n\nFive computer models from major weather centres predict average rainfall "
               "from {lo} mm ({lom}) to {hi} mm ({him}). ",
        "agree": "The models **broadly agree**, so the forecast is more reliable.",
        "disagree": "The models **disagree noticeably**, so don't lean too hard on the amounts.",
        "h_week": "\n## Next 7 days\n",
        "table": "| Day | Chance of rain | Moderate (> 10 mm) | Usual | Outlook |\n|---|---|---|---|---|",
        "low": " (hard to call)",
        "check": "\n## How did yesterday's forecast do?\n\nThe forecast for {day} gave an average chance of **{p}**; in the end **{obs}** "
                 "of stations had at least 1 mm ({n} stations with complete data). {verdict}",
        "close": "The forecast was close.", "over": "The forecast was a little too high.", "under": "It rained more than forecast.",
    },
}


REGION_HEAVY = 0.35   # P(mưa ≥ 25 mm ở đâu đó trong vùng) đủ đáng nhắc trong "Tóm lại" (tần suất nền ~ 21 %)


def category(p1: float, p10: float | None, p25: float | None) -> str:
    """Cùng ngưỡng với web/lib/narrative.ts."""
    if (p25 or 0) >= 0.25:
        return "heavy"
    if (p10 or 0) >= 0.4:
        return "likelyMod"
    if p1 >= 0.6:
        return "likely"
    if p1 >= 0.35:
        return "chance"
    if p1 >= 0.15:
        return "slight"
    return "dry"


def nearest_region(lat: float, lon: float) -> str:
    return min(REGIONS, key=lambda r: (REGIONS[r][0] - lat) ** 2 + (REGIONS[r][1] - lon) ** 2)


def vs_clim(p: float, clim: float | None) -> str | None:
    if not clim:
        return None
    r = p / clim
    return "above" if r >= 1.25 else "below" if r <= 0.75 else "near"


def frac_text(lang: str, f: float) -> str:
    """Tỷ lệ trạm có P ≥ 50 %: "gần như mọi trạm" khi ≥ 99 %, ngược lại "khoảng N % số trạm"."""
    if f >= 0.99:
        return "gần như mọi trạm" if lang == "vi" else "almost every station is"
    return f"khoảng {pct(f, lang)} số trạm" if lang == "vi" else f"about {pct(f, lang)} of stations are"


def summary_text(lang: str, days: list[dict], heavy_regions: list[tuple] | None = None) -> str:
    """Đoạn "Tóm lại" 2–3 câu bằng lời thường: ngày đầu, ngày dễ / ít mưa nhất trong 5 ngày, mưa to."""
    T = TXT[lang]
    P = lambda x: pct(x, lang)  # noqa: E731
    wd = lambda d: f"{WEEKDAY[lang][d.weekday()]} {dm(d, lang)}"  # noqa: E731
    d1, week = days[0], days[:5]
    out = [T["sum_day"].format(day=wd(d1["day"]), cat=CAT[lang][category(d1["p1"], d1["p10"], d1["p25"])], p1=P(d1["p1"]))]
    wet, dry = max(week, key=lambda d: d["p1"]), min(week, key=lambda d: d["p1"])
    if wet["p1"] - dry["p1"] >= 0.1:
        out.append(T["sum_week"].format(wday=wd(wet["day"]), wp=P(wet["p1"]), dday=wd(dry["day"]), dp=P(dry["p1"])))
    else:
        out.append(T["sum_flat"].format(p=P(sum(d["p1"] for d in week) / len(week))))
    heavy = [wd(d["day"]) for d in week if (d["p25"] or 0) >= 0.15]
    if heavy_regions:   # (ngày, vùng, P≥25) từ cal-region, hạn 1–3, P ≥ REGION_HEAVY
        where = {"vi": "; ở đâu đó ", "en": "; somewhere in "}[lang].join(f"{REGION_NAME[lang][r]} {wd(d)} ({P(p)})" for d, r, p in heavy_regions[:3])
        out.append(T["sum_region"].format(where=where))
    else:
        out.append(T["sum_heavy"].format(days=", ".join(heavy)) if heavy else T["sum_noheavy"])
    return " ".join(out)


def outlook_text(lang: str, issue: date, days: list[dict], regions: list[tuple[str, float]], raw: dict[str, float],
                 check: dict | None, y: date, heavy_regions: list[tuple] | None = None) -> tuple[str, str, str]:
    """Tiêu đề, tóm tắt, thân bài Markdown (hàm thuần, kiểm ở tests/test_blog_outlook.py)."""
    T = TXT[lang]
    P = lambda x: pct(x, lang)  # noqa: E731
    wd = lambda d: f"{WEEKDAY[lang][d.weekday()]} {dm(d, lang)}"  # noqa: E731
    cat = lambda d: CAT[lang][category(d["p1"], d["p10"], d["p25"])]  # noqa: E731
    d1 = days[0]
    title = T["title"].format(issue=dmy(issue, lang), day=wd(d1["day"]), cat=cat(d1))
    summary = summary_text(lang, days, heavy_regions)
    body = [T["h_sum"], T["lead"].format(issue=dmy(issue, lang), day=wd(d1["day"]), cat=cat(d1), p1=P(d1["p1"]), word=chance_word(d1["p1"], lang), frac=frac_text(lang, d1["frac"]),
                                         p10=T["p10"].format(p10=P(d1["p10"])) if d1["p10"] is not None else "")]
    v = vs_clim(d1["p1"], d1["clim"])
    if v:
        body.append(T["vs"][v].format(clim=P(d1["clim"])))
    if len(regions) >= 2:
        body.append(T["region"].format(hi=REGION_NAME[lang][regions[0][0]], hp=P(regions[0][1]),
                                       lo=REGION_NAME[lang][regions[-1][0]], lp=P(regions[-1][1])))
    if len(raw) >= 2:
        lom, him = min(raw, key=raw.get), max(raw, key=raw.get)
        body.append(T["raw"].format(lo=num(raw[lom], lang), lom=lom, hi=num(raw[him], lang), him=him)
                    + (T["agree"] if raw[him] - raw[lom] < 3 else T["disagree"]))
    body += [T["h_week"], T["table"]]
    for d in days:
        body.append(f"| {wd(d['day'])} | {P(d['p1'])} | {P(d['p10']) if d['p10'] is not None else '–'} | "
                    f"{P(d['clim']) if d['clim'] else '–'} | {cat(d)}{T['low'] if d['low'] else ''} |")
    if check:
        diff = check["p"] - check["obs"]
        verdict = T["close"] if abs(diff) < 0.15 else T["over"] if diff > 0 else T["under"]
        body.append(T["check"].format(day=wd(y), p=P(check["p"]), obs=P(check["obs"]), n=check["n"], verdict=verdict))
    return title, summary, "\n".join(body)


def latest_issue(cur) -> tuple:
    """Ngày phát hành mới nhất của bản chính trên cả 'latest' và 'parity' (ưu tiên latest khi cùng ngày) — như web.forecast_current."""
    cur.execute("""SELECT f.issue_date_sgt, f.selection FROM serving.forecast f JOIN serving.model_registry r
                   ON r.model_version = f.model_version AND r.role = 'current' WHERE f.selection IN ('latest', 'parity')
                   ORDER BY f.issue_date_sgt DESC, (f.selection = 'latest') DESC LIMIT 1""")
    return cur.fetchone() or (None, None)


def outlook(cur, nm: dict) -> dict | None:
    """Nhận định cho lần phát hành mới nhất của bản chính (CURRENT, selection latest)."""
    issue, sel = latest_issue(cur)
    if issue is None:
        return None
    base = f"""FROM serving.forecast f JOIN serving.model_registry r ON r.model_version = f.model_version AND r.role = 'current'
              WHERE f.selection = '{sel}' AND f.issue_date_sgt = %s"""
    cur.execute(f"""SELECT target_day_sgt, lead_d, avg(p_ge_1), avg(p_ge_10), avg(p_ge_25), avg(p_clim), avg(pred_mm),
                           avg((p_ge_1 >= 0.5)::int), bool_or(confidence = 'low'), count(*) {base}
                    GROUP BY 1, 2 ORDER BY 2""", (issue,))
    days = [dict(zip(("day", "lead", "p1", "p10", "p25", "clim", "mm", "frac", "low", "n"), r)) for r in cur.fetchall()]
    if not days or days[0]["n"] < 20:
        return None
    for d in days:
        d["frac"] = float(d["frac"])
    cur.execute(f"SELECT station_lat, station_lon, p_ge_1 {base} AND lead_d = %s", (issue, days[0]["lead"]))
    reg: dict[str, list[float]] = {}
    for la, lo, p in cur.fetchall():
        reg.setdefault(nearest_region(la, lo), []).append(p)
    regions = sorted(((k, sum(v) / len(v)) for k, v in reg.items()), key=lambda x: -x[1])
    cur.execute(f"SELECT {', '.join(f'avg(fcst_{m}_mm)' for m in MODELS)} {base} AND lead_d = %s", (issue, days[0]["lead"]))
    raw = {MODELS[m]: v for m, v in zip(MODELS, cur.fetchone()) if v is not None}
    y = issue - timedelta(days=1)                         # hôm qua: dự báo hạn 1 ngày (phát hành hôm kia) so với thực đo
    cur.execute("""SELECT avg(f.p_ge_1), avg((o.rain_mm >= 1)::int)::float8, count(*) FROM serving.forecast f
                   JOIN serving.model_registry r ON r.model_version = f.model_version AND r.role = 'current'
                   JOIN serving.obs_daily o ON o.station_id = f.station_id AND o.day_sgt = f.target_day_sgt AND o.is_label_valid
                   WHERE f.selection = 'latest' AND f.lead_d = 1 AND f.target_day_sgt = %s""", (y,))
    yp, yobs, yn = cur.fetchone()
    check = {"p": yp, "obs": yobs, "n": yn} if yn and yn >= 20 else None
    post = {"slug": f"outlook-{issue.isoformat()}", "kind": "outlook", "tags": ["outlook"],
            "published_at": datetime.now(SGT).replace(microsecond=0),
            "data": {"outlook": [{"day": d["day"].isoformat(), "p1": round(d["p1"], 3),
                                  "p10": None if d["p10"] is None else round(d["p10"], 3),
                                  "clim": None if d["clim"] is None else round(d["clim"], 3), "mm": round(d["mm"], 1), "low": d["low"]}
                                 for d in days]}}
    heavy_regions = []
    try:
        cur.execute("""SELECT target_day_sgt, region, p_ge_25 FROM serving.forecast_region
                       WHERE issue_date_sgt = %s AND lead_d <= 3 AND p_ge_25 >= %s
                       ORDER BY target_day_sgt, p_ge_25 DESC""", (issue, REGION_HEAVY))
        seen = set()
        for d_, r_, p_ in cur.fetchall():       # mỗi ngày giữ vùng cao nhất
            if d_ not in seen:
                seen.add(d_)
                heavy_regions.append((d_, r_, p_))
    except psycopg.errors.UndefinedTable:
        cur.connection.rollback()
    for lang in ("vi", "en"):
        post[f"title_{lang}"], post[f"summary_{lang}"], post[f"body_{lang}"] = outlook_text(lang, issue, days, regions, raw, check, y,
                                                                                         heavy_regions)
    return post


UPSERT = """
INSERT INTO blog.post (slug, kind, status, title_vi, title_en, summary_vi, summary_en, body_vi, body_en, tags, data, auto,
                       published_at, updated_at)
VALUES (%(slug)s, %(kind)s, 'published', %(title_vi)s, %(title_en)s, %(summary_vi)s, %(summary_en)s, %(body_vi)s, %(body_en)s,
        %(tags)s, %(data)s, true, %(published_at)s, now())
ON CONFLICT (slug) DO UPDATE SET
  title_vi = EXCLUDED.title_vi, title_en = EXCLUDED.title_en, summary_vi = EXCLUDED.summary_vi, summary_en = EXCLUDED.summary_en,
  body_vi = EXCLUDED.body_vi, body_en = EXCLUDED.body_en, tags = EXCLUDED.tags, data = EXCLUDED.data, updated_at = now()
WHERE NOT blog.post.edited AND blog.post.auto
"""


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dsn", default=os.environ.get("RF_PG_DSN"))
    ap.add_argument("--weeks", type=int, default=8, help="số tuần gần nhất")
    ap.add_argument("--months", type=int, default=6, help="số tháng gần nhất")
    ap.add_argument("--since", default=None, help="bài sự kiện từ ngày này (mặc định 120 ngày trước)")
    ap.add_argument("--event-stations", type=int, default=10, help="số trạm có cảnh báo tối thiểu để thành bài sự kiện")
    ap.add_argument("--only", choices=["outlook"], help="chỉ sinh một loại (cron nhận định dự báo sau 08:00 SGT)")
    ap.add_argument("--dry-run", action="store_true", help="in tiêu đề, không ghi")
    args = ap.parse_args()
    if not args.dsn:
        sys.exit("LỖI: thiếu RF_PG_DSN")
    with psycopg.connect(args.dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT max(day_sgt) FROM serving.history_island_day WHERE n_stations >= 20")
        last = cur.fetchone()[0]
        nm = names(cur)
        if args.only == "outlook":
            p = outlook(cur, nm)
            posts = [p] if p else []
        else:
            posts = auto_posts(cur, last, nm, args)
        for p in posts:
            print(f"{p['kind']:8} {p['slug']:28} {p['title_vi']}")
        if args.dry_run:
            return
        for p in posts:
            cur.execute(UPSERT, {**p, "data": json.dumps(p["data"], ensure_ascii=False, default=str)})
        conn.commit()
        print(f"đã ghi {len(posts)} bài (bỏ qua bài đã sửa tay)", file=sys.stderr)


def auto_posts(cur, last: date, nm: dict, args) -> list[dict]:
    posts: list[dict] = []
    last_monday = last - timedelta(days=(last.weekday() + 1) % 7 + 6)  # thứ Hai của tuần trọn vẹn gần nhất
    for k in range(args.weeks):
        p = weekly(cur, last_monday - timedelta(weeks=k), nm)
        if p:
            posts.append(p)
    m = last.replace(day=1)
    for _ in range(args.months + 1):
        p = monthly(cur, m, nm)
        if p:
            posts.append(p)
        m = (m - timedelta(days=1)).replace(day=1)
    since = date.fromisoformat(args.since) if args.since else last - timedelta(days=120)
    posts += events(cur, since, last, args.event_stations, nm)
    return posts


if __name__ == "__main__":
    main()
