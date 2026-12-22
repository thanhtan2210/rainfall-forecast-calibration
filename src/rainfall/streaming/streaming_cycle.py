"""Một chu kỳ live trong MỘT JVM: obs.rain → fcst.nwp → fcst.nea → áp mô hình + chấm điểm (→ SYNOP Việt Nam, bước phụ), mỗi bước `available-now` rồi thoát.

Thay cho việc để ba job streaming chạy liên tục (mỗi job giữ ~1,8 GB, và hai JVM không vừa giới hạn 2300 MB của container):
cron trên server gọi chu kỳ này mỗi 15 phút, ngoài lúc chạy Spark không tốn RAM. Logic xử lý là của chính ba job
(`run()` của streaming_obs_rain.py / streaming_fcst_nwp.py / streaming_serve_score.py) nên kết quả giống hệt khi chạy riêng.
Kafka giữ bản ghi (obs.rain 7 ngày, fcst.nwp 30 ngày) và checkpoint ghi vị trí đã đọc, nên chu kỳ bị lỡ chỉ làm chậm, không mất dữ liệu.

Mỗi chu kỳ ghi một dòng JSON vào --log (mặc định /data/logs/cycle.jsonl): thời điểm, thời gian và thống kê từng bước,
trạng thái ok/error. Bước lỗi → dừng các bước sau, thoát mã 1 (lần sau chạy tiếp từ checkpoint).

  SPARK_APP=/app/src/rainfall/streaming/streaming_cycle.py /app/ops/spark-submit-obs-rain.sh [--steps obs fcst serve] [--log ...]
"""
import argparse
import json
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

from rainfall.common.spark_common import spark_session
from rainfall.streaming import (
    streaming_fcst_nea,
    streaming_fcst_nwp,
    streaming_obs_rain,
    streaming_serve_score,
    streaming_vn,
)

STEPS = {"obs": streaming_obs_rain, "fcst": streaming_fcst_nwp, "nea": streaming_fcst_nea, "serve": streaming_serve_score,
         "vn": streaming_vn}
# Bước phụ (Việt Nam): lỗi được ghi vào log nhưng không làm chu kỳ thành `error`, để đồng bộ Postgres của Singapore
# (chạy sau chu kỳ khi mã thoát = 0) không bị chặn. Đặt cuối STEPS nên không ảnh hưởng các bước Singapore.
OPTIONAL = {"vn"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--steps", nargs="+", default=list(STEPS), choices=list(STEPS))
    ap.add_argument("--log", default="/data/logs/cycle.jsonl")
    args = ap.parse_args()

    rec = {"started": now(), "status": "ok", "steps": {}}
    t_all = time.time()
    spark = spark_session("streaming_cycle")
    try:
        for name in args.steps:
            mod = STEPS[name]
            t0 = time.time()
            print(f"== {name} ({now()})", flush=True)
            try:
                stats = mod.run(spark, mod.parse_args(["--trigger", "available-now"]))
            except BaseException as e:            # gồm cả SystemExit (vd thiếu mô hình)
                rec["steps"][name] = {"seconds": round(time.time() - t0, 1), "error": f"{type(e).__name__}: {e}"}
                traceback.print_exc()
                if name in OPTIONAL and not isinstance(e, KeyboardInterrupt):
                    rec["optional_error"] = name
                    continue
                rec["status"] = "error"
                break
            rec["steps"][name] = {"seconds": round(time.time() - t0, 1), **(stats or {})}
            spark.catalog.clearCache()            # trả bộ nhớ cache của bước trước
    finally:
        rec["finished"] = now()
        rec["seconds"] = round(time.time() - t_all, 1)
        try:
            Path(args.log).parent.mkdir(parents=True, exist_ok=True)
            with open(args.log, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError as e:
            print(f"không ghi được log {args.log}: {e}", file=sys.stderr)
        print(json.dumps(rec, ensure_ascii=False), flush=True)
        spark.stop()
    return 0 if rec["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
