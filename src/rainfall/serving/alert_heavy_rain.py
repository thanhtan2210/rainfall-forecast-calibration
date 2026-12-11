"""Cảnh báo mưa lớn gần thời gian thực: Kafka `obs.rain` → `alerts.rain` + Postgres `serving.alert`; kèm mưa mới nhất của
mỗi trạm → `serving.obs_latest` (mỗi 30 giây, cho trang "mưa hiện tại" của web).

Consumer Python thường trực (service compose `alert`, ~50 MB) thay vì Spark: cần phát trong vài chục giây, không đợi chu kỳ
15 phút. Logic ở `AlertEngine` (thuần Python, không I/O) — cùng engine chạy với Kafka (mặc định) hoặc với bronze Parquet
(`--from-bronze`, để rainfall.verify.verify_alerts so với bản tính lại DuckDB).

Quy tắc (config/alerts.json), theo từng trạm, trên mốc 5 phút (event_time = cuối khoảng):
  - tổng cuộn của cửa sổ `window_min` kết thúc tại mốc hiện tại (giá trị theo khóa event_time: bản sau ghi đè bản trước);
  - đợt mưa: bắt đầu ở mốc có mưa (> 0) đầu tiên sau > `dry_gap_min` phút không mưa; episode_start = mốc đó;
  - cảnh báo một lần cho mỗi (trạm, mức, đợt), tại mốc đầu tiên tổng cuộn ≥ ngưỡng;
  - status = 'late' khi event_time cũ hơn `late_after_min` so với lúc phát hiện (replay/lấp khoảng trống), ngược lại 'live'.
    Không rẽ nhánh theo producer_mode (docs/design/data_flows.md mục 0.2).
Luồng nhảy lùi > 3 giờ (một đợt replay mới trong topic) → trạng thái của trạm được dựng lại từ đầu.
Khởi động: tìm offset của (bây giờ − 3 giờ) theo timestamp Kafka để dựng lại cửa sổ; cảnh báo trùng bị bỏ ở Postgres
(ON CONFLICT DO NOTHING) nên chạy lại không phát trùng vào bảng.

  python -m rainfall.serving.alert_heavy_rain                         # consumer (service compose `alert`)
  python -m rainfall.serving.alert_heavy_rain --from-bronze --start 2026-09-01 --end 2026-11-22 --out alerts.jsonl
"""
import argparse
import json
import os
import signal
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from rainfall.common.config import SGT, UTC
from rainfall.common.paths import ROOT

RESET_BACK = timedelta(hours=3)


class AlertEngine:
    def __init__(self, cfg: dict):
        self.levels = [(lv["level"], timedelta(minutes=lv["window_min"]), float(lv["threshold_mm"])) for lv in cfg["levels"]]
        self.keep = max(w for _, w, _ in self.levels)
        self.dry_gap = timedelta(minutes=cfg["dry_gap_min"])
        self.late_after = timedelta(minutes=cfg["late_after_min"])
        self.vals: dict[str, dict[datetime, float]] = defaultdict(dict)   # trạm → {event_time: mm}
        self.maxt: dict[str, datetime] = {}
        self.last_wet: dict[str, datetime] = {}
        self.ep_start: dict[str, datetime] = {}
        self.fired: set[tuple] = set()

    def _reset(self, st: str) -> None:
        self.vals.pop(st, None)
        self.maxt.pop(st, None)
        self.last_wet.pop(st, None)
        self.ep_start.pop(st, None)

    def process(self, st: str, et: datetime, mm: float | None, now: datetime) -> list[dict]:
        if mm is None:
            return []
        if st in self.maxt and et < self.maxt[st] - RESET_BACK:
            self._reset(st)                                   # đợt replay mới trong topic
        v = self.vals[st]
        v[et] = mm
        if et >= self.maxt.get(st, et):
            self.maxt[st] = et
            cut = et - self.keep - timedelta(minutes=5)
            for k in [k for k in v if k <= cut]:
                del v[k]
        if mm > 0:
            lw = self.last_wet.get(st)
            if lw is None or et - lw > self.dry_gap:
                self.ep_start[st] = et
            if lw is None or et > lw:
                self.last_wet[st] = et
        ep = self.ep_start.get(st)
        if ep is None or et < ep:
            return []
        out = []
        for level, win, thr in self.levels:
            key = (st, level, ep)
            if key in self.fired:
                continue
            total = round(sum(x for t, x in v.items() if et - win < t <= et), 3)
            if total >= thr:
                self.fired.add(key)
                out.append({"station_id": st, "level": level, "episode_start": ep, "event_time": et,
                            "window_min": int(win.total_seconds() // 60), "rain_mm": total, "threshold_mm": thr,
                            "detected_time": now, "status": "late" if now - et > self.late_after else "live"})
        return out


class Latest:
    """Mưa mới nhất của mỗi trạm cho web (serving.obs_latest): mốc 5 phút cuối, tổng 1 / 3 / 24 giờ và từ 00:00 SGT.
    Giữ {mốc: mm} 27 giờ gần nhất của mỗi trạm (bản ghi sửa giá trị ghi đè đúng mốc, không cộng trùng)."""
    KEEP = timedelta(hours=27)

    def __init__(self) -> None:
        self.vals: dict[str, dict[datetime, float]] = defaultdict(dict)
        self.dirty: set[str] = set()

    def update(self, st: str, et: datetime, mm: float | None) -> None:
        if mm is None:
            return
        v = self.vals[st]
        v[et] = mm
        top = max(v)
        for k in [k for k in v if k <= top - self.KEEP]:
            del v[k]
        self.dirty.add(st)

    def row(self, st: str, now: datetime) -> dict:
        v = self.vals[st]
        top = max(v)
        win = lambda h: round(sum(x for t, x in v.items() if top - timedelta(hours=h) < t <= top), 3)  # noqa: E731
        today = now.astimezone(SGT).date()
        return {"station_id": st, "event_time": top, "rain_5min": v[top], "rain_1h": win(1), "rain_3h": win(3),
                "rain_24h": win(24), "today_sgt": today,
                "rain_today": round(sum(x for t, x in v.items() if (t - timedelta(minutes=5)).astimezone(SGT).date() == today), 3),
                "updated_at": now}

    def flush(self, db, now: datetime) -> int:
        """Upsert các trạm có bản ghi mới; trả số trạm đã ghi."""
        rows = [self.row(st, now) for st in sorted(self.dirty)]
        self.dirty.clear()
        if rows:
            with db.cursor() as cur:
                cur.executemany(
                    "INSERT INTO serving.obs_latest (station_id, event_time, rain_5min, rain_1h, rain_3h, rain_24h, today_sgt, "
                    "rain_today, updated_at) VALUES (%(station_id)s, %(event_time)s, %(rain_5min)s, %(rain_1h)s, %(rain_3h)s, "
                    "%(rain_24h)s, %(today_sgt)s, %(rain_today)s, %(updated_at)s) ON CONFLICT (station_id) DO UPDATE SET "
                    "event_time = EXCLUDED.event_time, rain_5min = EXCLUDED.rain_5min, rain_1h = EXCLUDED.rain_1h, "
                    "rain_3h = EXCLUDED.rain_3h, rain_24h = EXCLUDED.rain_24h, today_sgt = EXCLUDED.today_sgt, "
                    "rain_today = EXCLUDED.rain_today, updated_at = EXCLUDED.updated_at "
                    # replay / nạp bù gửi bản ghi cũ vào cùng topic: không để số cũ đè lên mưa hiện tại
                    "WHERE serving.obs_latest.event_time <= EXCLUDED.event_time", rows)
        return len(rows)


def iso(d: datetime) -> str:
    return d.astimezone(UTC).isoformat()


def run_bronze(engine: AlertEngine, args) -> None:
    import duckdb
    con = duckdb.connect()
    bronze = (Path(args.data_dir) / "bronze/obs_rain").as_posix()
    rows = con.execute(f"""SELECT station_id, strftime(event_time AT TIME ZONE 'UTC', '%Y-%m-%dT%H:%M:%S') AS et, value_mm
        FROM read_parquet('{bronze}/event_date_sgt=*/part-0000.parquet', hive_partitioning=true)
        WHERE event_date_sgt BETWEEN DATE '{args.start}' AND DATE '{args.end}'
        ORDER BY event_time, station_id""").fetchall()
    out = open(args.out, "w", encoding="utf-8")
    n = 0
    for st, et, mm in rows:
        t = datetime.fromisoformat(et).replace(tzinfo=UTC)
        for a in engine.process(st, t, mm, now=t):
            out.write(json.dumps({k: iso(v) if isinstance(v, datetime) else v for k, v in a.items()}) + "\n")
            n += 1
    print(f"{len(rows):,} bản ghi → {n} cảnh báo → {args.out}")


def run_kafka(engine: AlertEngine, args) -> None:
    import psycopg
    from confluent_kafka import Consumer, TopicPartition

    from rainfall.common.kafka_common import BOOTSTRAP, KafkaSender
    stop = False

    def _stop(*_):
        nonlocal stop
        stop = True
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    c = Consumer({"bootstrap.servers": args.bootstrap or BOOTSTRAP, "group.id": args.group,
                  "enable.auto.commit": True, "auto.offset.reset": "latest",
                  # mặc định librdkafka tải trước tới 64 MB/partition → vượt mem_limit 128m khi đọc lại một đợt replay
                  # (queued.min.messages mặc định 100 000 message/partition ≈ 30 MB mỗi partition)
                  "queued.min.messages": 1000, "queued.max.messages.kbytes": 1024, "fetch.max.bytes": 1048576,
                  "max.partition.fetch.bytes": 262144})
    md = c.list_topics(args.topic, timeout=10).topics[args.topic]
    start_ms = int((time.time() - Latest.KEEP.total_seconds()) * 1000)   # 27 giờ: đủ cho cửa sổ 3 giờ và mưa từ 00:00
    parts = c.offsets_for_times([TopicPartition(args.topic, p, start_ms) for p in md.partitions], timeout=10)
    c.assign(parts)                                  # dựng lại cửa sổ 3 giờ gần nhất
    sender = KafkaSender(args.bootstrap or BOOTSTRAP, "alert-heavy-rain")
    db = psycopg.connect(os.environ["RF_PG_DSN"], autocommit=True)
    db.execute((ROOT / "sql/serving.sql").read_text(encoding="utf-8"))
    latest = Latest()
    n_msg = n_alert = 0
    t_log = t_flush = time.time()
    print(f"đọc {args.topic} từ {datetime.fromtimestamp(start_ms / 1000, UTC):%Y-%m-%d %H:%M}Z, nhóm {args.group}", flush=True)
    while not stop:
        msgs = c.consume(100, timeout=1.0)
        now = datetime.now(UTC)
        for m in msgs:
            if m.error():
                continue
            r = json.loads(m.value())
            et = datetime.fromisoformat(r["event_time"]).astimezone(UTC)
            n_msg += 1
            latest.update(r["station_id"], et, r.get("value_mm"))
            for a in engine.process(r["station_id"], et, r.get("value_mm"), now):
                cur = db.execute(
                    "INSERT INTO serving.alert (station_id, level, episode_start, event_time, window_min, rain_mm, "
                    "threshold_mm, detected_time, status) VALUES (%(station_id)s, %(level)s, %(episode_start)s, "
                    "%(event_time)s, %(window_min)s, %(rain_mm)s, %(threshold_mm)s, %(detected_time)s, %(status)s) "
                    "ON CONFLICT DO NOTHING", a)
                if cur.rowcount:                     # chỉ gửi Kafka cảnh báo mới
                    sender.send("alerts.rain", a["station_id"], a)
                    n_alert += 1
                    print(f"CẢNH BÁO {a['status']} {a['station_id']} {a['level']}: {a['rain_mm']} mm/"
                          f"{a['window_min']}' lúc {a['event_time']:%Y-%m-%d %H:%M}Z", flush=True)
        if time.time() - t_flush > 30:              # serving.obs_latest cho trang mưa hiện tại của web
            latest.flush(db, now)
            t_flush = time.time()
        if time.time() - t_log > 600:
            print(f"đã đọc {n_msg:,} bản ghi, {n_alert} cảnh báo mới, {len(engine.vals)} trạm", flush=True)
            t_log = time.time()
    sender.flush(10)
    c.close()
    db.close()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=str(ROOT / "config/alerts.json"))
    ap.add_argument("--bootstrap")
    ap.add_argument("--topic", default="obs.rain")
    ap.add_argument("--group", default="rf-alert")
    ap.add_argument("--from-bronze", action="store_true")
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--out", default="/tmp/alerts.jsonl")
    args = ap.parse_args()
    engine = AlertEngine(json.loads(Path(args.config).read_text(encoding="utf-8")))
    (run_bronze if args.from_bronze else run_kafka)(engine, args)


if __name__ == "__main__":
    main()
