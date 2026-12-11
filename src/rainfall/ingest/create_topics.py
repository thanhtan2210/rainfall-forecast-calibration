"""Tạo (hoặc cập nhật) bốn topic của docs/design/data_flows.md mục 8. Chạy lại nhiều lần an toàn.

  topic            key           partition  cleanup
  obs.rain         station_id    3          delete, 7 ngày
  ref.stations     station_id    1          compact
  fcst.nwp         cell_id       3          delete, 30 ngày
  fcst.nwp.runs    model         1          compact

Topic đã có: chỉ cập nhật cấu hình (retention, cleanup); số partition chỉ được tăng, không giảm, nên nếu khác sẽ
báo cảnh báo thay vì đổi. Replication factor 1 (một broker).

  python -m rainfall.ingest.create_topics [--bootstrap localhost:9092] [--describe]
"""
import argparse
import io
import sys

from confluent_kafka.admin import AdminClient, AlterConfigOpType, ConfigEntry, ConfigResource, NewTopic

from rainfall.common.kafka_common import BOOTSTRAP, TOPICS


def main() -> None:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bootstrap", default=BOOTSTRAP)
    ap.add_argument("--describe", action="store_true", help="chỉ in trạng thái hiện tại")
    args = ap.parse_args()
    admin = AdminClient({"bootstrap.servers": args.bootstrap})
    md = admin.list_topics(timeout=15)
    existing = {t: len(m.partitions) for t, m in md.topics.items() if not t.startswith("__")}

    if not args.describe:
        new = [NewTopic(t, num_partitions=n, replication_factor=1, config=cfg)
               for t, (n, cfg) in TOPICS.items() if t not in existing]
        for t, f in (admin.create_topics(new) if new else {}).items():
            f.result()
            print(f"đã tạo {t}")
        inc = [ConfigResource(ConfigResource.Type.TOPIC, t, incremental_configs=[
                   ConfigEntry(k, v, incremental_operation=AlterConfigOpType.SET) for k, v in cfg.items()])
               for t, (_, cfg) in TOPICS.items() if t in existing]
        for r, f in (admin.incremental_alter_configs(inc) if inc else {}).items():   # danh sách rỗng → ValueError
            f.result()
            print(f"đã cập nhật cấu hình {r.name}")
        for t, (n, _) in TOPICS.items():
            if t in existing and existing[t] != n:
                print(f"CẢNH BÁO: {t} có {existing[t]} partition, thiết kế {n} (không tự đổi)")
        md = admin.list_topics(timeout=15)

    cfgs = admin.describe_configs([ConfigResource(ConfigResource.Type.TOPIC, t) for t in TOPICS])
    for t in TOPICS:
        m = md.topics.get(t)
        if m is None:
            print(f"{t}: CHƯA CÓ")
            continue
        conf = {k: v.value for k, v in cfgs[ConfigResource(ConfigResource.Type.TOPIC, t)].result().items()
                if k in ("cleanup.policy", "retention.ms")}
        print(f"{t}: {len(m.partitions)} partition, {conf}")


if __name__ == "__main__":
    main()
