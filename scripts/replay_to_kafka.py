"""Replay: đọc bronze Parquet đã có và gửi lại vào CÙNG topic với producer live (docs/data_flows.md mục 0.2, 1.8, 2.8).

Thứ tự gửi = tăng dần theo event_time (rồi station_id / cell_id), nên consumer thấy dữ liệu như đang chạy trực tiếp.
Bản ghi giữ nguyên `ingest_time` của bronze, đặt `producer_mode = "replay"`; code streaming không rẽ nhánh theo mode.

Nguồn (--source, nhiều giá trị được; mặc định obs):
  ref        bronze/ref_stations      → ref.stations   (key station_id; chỉ gửi khi trạm đổi so với ngày trước)
  obs        bronze/obs_rain          → obs.rain       (key station_id; lọc theo event_date_sgt)
  fcst       bronze/fcst_nwp          → fcst.nwp       (key cell_id; Previous Runs; lọc theo ngày UTC của event_time)
  fcst-live  bronze/fcst_nwp_live     → fcst.nwp       (key cell_id; lọc theo ngày UTC của event_time)
  runs       bronze/fcst_nwp_runs     → fcst.nwp.runs  (key model; lọc theo ngày UTC của init_time)
  met-raw    raw/nea/met/<biến>/date=D → obs.met       (key station_id; response thô của check_nea_met.py hoặc
             backfill met, chuẩn hóa bằng normalize_nea_met_page như producer live; ingest_time = lúc tải)

Khoảng ngày --start/--end (bao gồm cả hai đầu). Với obs là event_date_sgt: phân vùng ngày D chứa các mốc 00:00 … 23:55 SGT
của D; mốc 24:00 của D nằm ở phân vùng D+1, nên muốn tổng ngày SGT của D đủ thì --end phải là D+1.

Tốc độ: --speed N = nhanh hơn thời gian thực N lần (1000 ≈ 1 ngày dữ liệu / 86 s); --max-rate R = tối đa R bản ghi/giây;
không đặt = nhanh nhất có thể.

  .venv/Scripts/python scripts/replay_to_kafka.py --source ref obs --start 2026-09-01 --end 2026-10-01 [--speed 1000]
"""
import argparse
import io
import sys
import time
from datetime import date, datetime
from pathlib import Path

import duckdb

from kafka_common import BOOTSTRAP, MET_VARS, KafkaSender, UTC, nea_obs_message, normalize_nea_met_page, TOPICS

ROOT = Path(__file__).resolve().parents[1]
CHUNK = 20000


def cast_ts(con, relation: str) -> str:
    """SELECT ... với mọi cột TIMESTAMPTZ ép sang TIMESTAMP (UTC; tránh phụ thuộc pytz của DuckDB)."""
    cols = con.execute(f"DESCRIBE SELECT * FROM {relation}").fetchall()
    rep = ", ".join(f"CAST({c[0]} AS TIMESTAMP) AS {c[0]}" for c in cols if c[1].startswith("TIMESTAMP WITH TIME ZONE"))
    return f"SELECT * REPLACE ({rep}) FROM {relation}" if rep else f"SELECT * FROM {relation}"


def rows(con, sql: str):
    cur = con.execute(sql)
    names = [d[0] for d in cur.description]
    while True:
        chunk = cur.fetchmany(CHUNK)
        if not chunk:
            return
        for r in chunk:
            yield dict(zip(names, r))


def utc(dt):
    return dt.replace(tzinfo=UTC) if isinstance(dt, datetime) and dt.tzinfo is None else dt


class Pacer:
    def __init__(self, speed: float | None, max_rate: float | None):
        self.speed, self.max_rate = speed, max_rate
        self.t0 = time.monotonic()
        self.e0: datetime | None = None
        self.n = 0

    def wait(self, event_time: datetime) -> None:
        self.n += 1
        if self.speed:
            if self.e0 is None:
                self.e0 = event_time
            due = (event_time - self.e0).total_seconds() / self.speed
        elif self.max_rate:
            due = self.n / self.max_rate
        else:
            return
        delay = due - (time.monotonic() - self.t0)
        if delay > 0.002:
            time.sleep(delay)


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", nargs="+", default=["obs"], choices=["ref", "obs", "fcst", "fcst-live", "runs", "met-raw"])
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--speed", type=float)
    ap.add_argument("--max-rate", type=float)
    ap.add_argument("--bootstrap", default=BOOTSTRAP)
    ap.add_argument("--data-dir", default=str(ROOT / "data"))
    ap.add_argument("--dry-run", action="store_true", help="đếm và in mẫu, không gửi")
    args = ap.parse_args()
    bronze = Path(args.data_dir) / "bronze"
    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    con = duckdb.connect()
    con.execute("SET TimeZone='UTC'")
    sender = None if args.dry_run else KafkaSender(args.bootstrap, "replay")
    pacer = Pacer(args.speed, args.max_rate)
    total = {}

    def emit(topic, key, value, event_time):
        pacer.wait(event_time)
        if sender is not None:
            sender.send(topic, key, value)
        total[topic] = total.get(topic, 0) + 1

    for src in args.source:
        t0 = time.monotonic()
        if src == "ref":
            con.execute(f"""CREATE OR REPLACE VIEW v AS SELECT * FROM read_parquet(
                '{bronze.as_posix()}/ref_stations/seen_date_sgt=*/part-*.parquet', hive_partitioning=true)
                WHERE seen_date_sgt BETWEEN DATE '{start}' AND DATE '{end}'""")
            last: dict[str, tuple] = {}
            for r in rows(con, cast_ts(con, "v") + " ORDER BY seen_date_sgt, station_id"):
                sig = (r["device_id"], r["name"], r["lat"], r["lon"])
                if last.get(r["station_id"]) == sig:
                    continue
                last[r["station_id"]] = sig
                v = {"schema_version": 1, "station_id": r["station_id"], "device_id": r["device_id"], "name": r["name"],
                     "lat": r["lat"], "lon": r["lon"], "seen_date_sgt": r["seen_date_sgt"].isoformat(),
                     "ingest_time": utc(r["ingest_time"]), "producer_mode": "replay"}
                emit("ref.stations", r["station_id"], v, datetime.combine(r["seen_date_sgt"], datetime.min.time(), UTC))
        elif src == "obs":
            con.execute(f"""CREATE OR REPLACE VIEW v AS SELECT * FROM read_parquet(
                '{bronze.as_posix()}/obs_rain/event_date_sgt=*/part-0000.parquet', hive_partitioning=true)
                WHERE event_date_sgt BETWEEN DATE '{start}' AND DATE '{end}'""")
            for r in rows(con, cast_ts(con, "v") + " ORDER BY event_time, station_id"):
                et = utc(r["event_time"])
                m = nea_obs_message(r["station_id"], et, r["value_mm"], r["reading_type"], utc(r["ingest_time"]),
                                    "replay", r["fetch_id"])
                emit("obs.rain", r["station_id"], m, et)
        elif src == "met-raw":
            import json
            from datetime import timedelta
            msgs = []
            for ep in MET_VARS:
                d = start
                while d <= end:
                    day_dir = Path(args.data_dir) / "raw/nea/met" / ep / f"date={d}"
                    if (day_dir / "_complete").exists():
                        ingest = datetime.fromisoformat((day_dir / "_complete").read_text(encoding="utf-8").strip())
                        for pg in sorted(day_dir.glob("page-*.json")):
                            body = json.loads(pg.read_text(encoding="utf-8"))
                            msgs += normalize_nea_met_page(body, ep, f"nea-{ep}-{d}-{pg.stem}", ingest, "replay")
                    d += timedelta(days=1)
            msgs.sort(key=lambda m: (m["event_time"], m["variable"], m["station_id"]))
            for m in msgs:
                emit("obs.met", m["station_id"], m, datetime.fromisoformat(m["event_time"]).astimezone(UTC))
        else:
            sub, topic, tcol = {"fcst": ("fcst_nwp/model=*/event_month=*/cell=*.parquet", "fcst.nwp", "event_time"),
                                "fcst-live": ("fcst_nwp_live/model=*/init_date=*/init=*.parquet", "fcst.nwp", "event_time"),
                                "runs": ("fcst_nwp_runs/model=*/init=*.parquet", "fcst.nwp.runs", "init_time")}[src]
            con.execute(f"""CREATE OR REPLACE VIEW v AS SELECT * FROM read_parquet(
                '{bronze.as_posix()}/{sub}', hive_partitioning=true, union_by_name=true)
                WHERE CAST({tcol} AS DATE) BETWEEN DATE '{start}' AND DATE '{end}'""")
            order = "event_time, cell_id" if topic == "fcst.nwp" else "init_time, model"
            for r in rows(con, cast_ts(con, "v") + f" ORDER BY {order}"):
                r = {k: utc(v) for k, v in r.items() if k not in ("event_month", "init_date", "cell")}
                if topic == "fcst.nwp":
                    r["producer_mode"] = "replay"
                    emit(topic, r["cell_id"], r, r["event_time"])
                else:
                    emit(topic, r["model"], r, r["init_time"])
        print(f"{src}: đã đọc xong sau {time.monotonic() - t0:.0f} s", flush=True)

    bad = sender.flush(120) if sender is not None else 0
    print("đã gửi:", {t: f"{n:,}" for t, n in total.items()}, "| lỗi giao nhận:", bad)
    if bad:
        print(sender.errors[:3])
        sys.exit(1)


if __name__ == "__main__":
    main()
