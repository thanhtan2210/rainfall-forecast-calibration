#!/usr/bin/env bash
# Điều khiển Docker trên server từ máy local (Git Bash/Linux/macOS). Server là bản dữ liệu chính:
#   ~/projects/rainfall-forecast-calibration/{data,models,.env} trên server — KHÔNG có code ở đó.
# Code chỉ ở máy local: `build` gửi mã nguồn (bỏ data/, models/, .git, .venv) qua ssh để build image; docker-compose.yml
# cũng được gửi qua stdin mỗi lần gọi, nên đường dẫn ./data, ./models trong compose tính theo thư mục project trên server.
#
#   ops/remote.sh build                    # build rf-spark:local và rf-py:local từ code hiện tại (kể cả chưa commit),
#                                              # rồi tạo lại container spark, nea-producer để chạy code mới
#   ops/remote.sh up | down | ps | logs [svc]
#   ops/remote.sh py <module|file.py> [args]   # python -m rainfall.… trong container py, ví dụ: py verify.verify_gold,
#                                              # py rainfall.verify.verify_gold hoặc py rainfall.verify.verify_gold (tìm theo tên file)
#   ops/remote.sh spark <cmd> [args]       # chạy trong container spark (giữ khóa chu kỳ: không chạy chồng với cron)
#   ops/remote.sh spark-d <cmd> [args]     # như trên nhưng chạy nền, KHÔNG giữ khóa (job chạy liên tục — tắt cron trước)
#   ops/remote.sh cycle                    # một chu kỳ: Spark (obs → fcst → serve) rồi đồng bộ Postgres
#   ops/remote.sh pg-setup                 # một lần: tạo database rainfall, role rf_writer/rf_reader, ghi .env
#   ops/remote.sh pg-blog-setup            # một lần: role rf_blog (web ghi blog.post), RF_PG_BLOG_DSN vào .env
#   ops/remote.sh install-schedule | uninstall-schedule   # cron trên server (dòng có nhãn "# rainfall")
#   ops/remote.sh status                   # cron, chu kỳ gần nhất, producer, offset Kafka, RAM
#   ops/remote.sh tunnel                   # ssh -L 9092 (Kafka) về máy local
#   ops/remote.sh build-web | web-logs       # web Next.js (rf-web, 127.0.0.1:3100; Tailscale https://…:10000)
#   ops/remote.sh reset                    # tạo lại sạch mọi container rainfall (chờ chu kỳ đang chạy xong)
#   ops/remote.sh reset --reboot           # khởi động lại cả server (chờ chu kỳ) qua /usr/local/sbin/reboot-co-bao.sh (root, tự báo Telegram)
#   (cron) khởi động lại server mỗi 12 giờ, 04:00 và 16:00 UTC, chờ chu kỳ xong; sudoers chỉ cho reboot-co-bao.sh, không tham số
#   (cron) Việt Nam: vn.ingest_ogimet --kafka mỗi 3 giờ; vn.serve_forecast 13:30 UTC (19:00 giờ VN + 30')
#   ops/remote.sh recover [--since ISO]    # nạp bù sau sự cố: mưa NEA + Previous Runs của khoảng mất (cron @reboot tự chạy)
#
# Đổi server/thư mục: biến môi trường RF_HOST, RF_DIR (RF_DIR phải là đường dẫn tuyệt đối khi dùng install-schedule).
set -euo pipefail

HOST="${RF_HOST:-thanhtan@quantumenia}"
DIR="${RF_DIR:-/home/thanhtan/projects/rainfall-forecast-calibration}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOCK=/tmp/rf-cycle.lock                            # một JVM Spark tại một thời điểm (giới hạn container 2300 MB)
PYRUN="docker run --rm --network host -u 1000:1000 --env-file .env -v $DIR/data:/app/data -v $DIR/models:/app/models rf-py:local"
SPARK_CYCLE='docker exec rf-spark sh -c "SPARK_APP=/app/src/rainfall/streaming/streaming_cycle.py /app/ops/spark-submit-obs-rain.sh"'

q() { printf '%q ' "$@"; }                         # trích dẫn đối số để đi qua ssh nguyên vẹn

py_mod() {                                         # tên module của đối số đầu của `py`: file .py (bất kỳ thư mục nào,
  case "$1" in                                     # tìm theo tên trong src/rainfall), rainfall.x.y hoặc x.y
    *.py) local f; f=$(cd "$REPO/src" && find rainfall -name "$(basename "$1")" | head -1)
          [ -n "$f" ] || { echo "không thấy $(basename "$1") trong src/rainfall" >&2; exit 1; }
          f=${f%.py}; echo "${f//\//.}" ;;
    rainfall.*) echo "$1" ;;
    *) echo "rainfall.$1" ;;
  esac
}

compose() {                                        # compose <đối số...>: chạy docker compose trên server
  ssh "$HOST" "cd $DIR && test -d data && test -d models || { echo 'Thiếu data/ hoặc models/ trong $DIR' >&2; exit 1; }
    docker compose -f - --project-directory . $(q "$@")" < "$REPO/docker-compose.yml"
}

build_image() {                                    # build_image <Dockerfile> <tag>
  echo ">> build $2" >&2
  tar -C "$REPO" --exclude=./data --exclude=./models --exclude=./.git --exclude='./.venv*' --exclude=./web --exclude=./docs/report --exclude=./docs/slides --exclude=./submission \
      --exclude='__pycache__' --exclude='*.pyc' --exclude=./.env -cf - . \
    | ssh "$HOST" "docker build -q -f $1 -t $2 -"
}

cycle_cmd() {                                      # lệnh shell của một chu kỳ (dùng cho `cycle` và cron)
  echo "cd $DIR && touch .env && mkdir -p data/logs && flock -n $LOCK sh -c '$SPARK_CYCLE >> data/logs/cycle.log 2>&1 && $PYRUN python -m rainfall.serving.sync_postgres >> data/logs/sync.log 2>&1 && { U=\$(sed -n s/^RF_KUMA_PUSH_URL=//p .env); [ -z \"\$U\" ] || curl -fsS -m 10 -o /dev/null \"\$U\" || echo kuma-push-loi >&2; }'"
  # Uptime Kuma (monitor Push): chỉ gọi khi Spark VÀ đồng bộ đều ok; URL đọc từ .env lúc chạy (không nằm trong crontab)
}

cmd="${1:-}"; shift || true
case "$cmd" in
  build)          build_image ops/docker/Dockerfile.spark rf-spark:local
                  build_image ops/docker/Dockerfile.py rf-py:local
                  # container thường trực dùng image lúc được tạo → tạo lại để chạy code mới; giữ khóa để không cắt ngang chu kỳ cron
                  echo ">> tạo lại spark, nea-producer, alert với image mới (chờ chu kỳ đang chạy nếu có)" >&2
                  ssh "$HOST" "cd $DIR && flock -w 1800 $LOCK docker compose -f - --project-directory . up -d --no-deps spark nea-producer alert" \
                    < "$REPO/docker-compose.yml" 2>&1 | grep -v '^ *Container .* Running' || true ;;
  build-web)      # next build cần ~1 GB RAM: giữ khóa chu kỳ để không chạy cùng Spark; rồi tạo lại container rf-web
                  echo ">> build rf-web:local (chờ chu kỳ đang chạy nếu có)" >&2
                  tar -C "$REPO" --exclude=web/node_modules --exclude=web/.next --exclude='web/.env*' --exclude=web/test-results                       -cf - ops/docker/Dockerfile.web web                     | ssh "$HOST" "flock -w 1800 $LOCK docker build -q -f ops/docker/Dockerfile.web -t rf-web:local -"
                  ssh "$HOST" "cd $DIR && docker compose -f - --project-directory . up -d --no-deps web" < "$REPO/docker-compose.yml" ;;
  reset)          if [ "${1:-}" = --reboot ]; then
                    echo ">> khởi động lại server (chờ chu kỳ đang chạy nếu có)" >&2
                    ssh "$HOST" "flock -w 1800 $LOCK sudo -n /usr/local/sbin/reboot-co-bao.sh" || {
                      echo "không reboot được: kiểm tra sudoers (thanhtan NOPASSWD: /usr/local/sbin/reboot-co-bao.sh \"\")" >&2; exit 1; }
                    echo "đã gửi lệnh reboot; sau ~4 phút cron @reboot tự nạp bù (data/logs/recover.log)" >&2
                  else
                    echo ">> tạo lại kafka, spark, nea-producer, alert, web (chờ chu kỳ đang chạy nếu có)" >&2
                    ssh "$HOST" "cd $DIR && flock -w 1800 $LOCK docker compose -f - --project-directory . up -d --force-recreate kafka spark nea-producer alert web"                       < "$REPO/docker-compose.yml"
                    ssh "$HOST" "free -m | head -2; docker ps --filter name=rf- --format '{{.Names}}	{{.Status}}'"
                  fi ;;
  recover)        compose run --rm -T py python -m rainfall.ingest.recover_gap "$@" ;;
  web-logs)       ssh "$HOST" "docker logs --tail 100 rf-web" ;;
  up)             compose up -d "$@" ;;
  down)           compose down "$@" ;;
  ps)             compose ps "$@" ;;
  logs)           compose logs --tail 100 "$@" ;;
  py)             m=$(py_mod "$1"); shift; compose run --rm -T py python -m "$m" "$@" ;;
  spark)          ssh "$HOST" "flock -w 1800 $LOCK docker exec rf-spark $(q "$@")" ;;
  spark-d)        compose exec -d spark "$@" ;;
  cycle)          ssh "$HOST" "$(cycle_cmd) ; rc=\$?; tail -1 $DIR/data/logs/cycle.jsonl; tail -1 $DIR/data/logs/sync.log; exit \$rc" ;;
  pg-setup)
    ssh "$HOST" bash -s -- "$DIR" <<'EOF'
set -euo pipefail
cd "$1"; touch .env; chmod 600 .env
if grep -q '^RF_PG_DSN=' .env; then echo "đã có RF_PG_DSN trong .env — bỏ qua"; exit 0; fi
pw() { python3 -c 'import secrets; print(secrets.token_urlsafe(24))'; }
W=$(pw); R=$(pw)
psql() { docker exec -i postgres psql -U admin -v ON_ERROR_STOP=1 -q "$@"; }
psql -d postgres <<SQL
CREATE ROLE rf_writer LOGIN PASSWORD '$W';
CREATE ROLE rf_reader LOGIN PASSWORD '$R';
CREATE DATABASE rainfall OWNER rf_writer;
SQL
psql -d rainfall <<SQL
REVOKE ALL ON DATABASE rainfall FROM PUBLIC;
GRANT CONNECT ON DATABASE rainfall TO rf_writer, rf_reader;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
SQL
{ echo "RF_PG_DSN=postgresql://rf_writer:$W@localhost:5432/rainfall"
  echo "RF_PG_READER_DSN=postgresql://rf_reader:$R@localhost:5432/rainfall"; } >> .env
echo "đã tạo database rainfall, role rf_writer/rf_reader; mật khẩu ghi vào $1/.env (600)"
EOF
    ;;
  pg-blog-setup)                                   # một lần: role rf_blog (web ghi blog.post), RF_PG_BLOG_DSN vào .env
    ssh "$HOST" bash -s -- "$DIR" <<'EOF'
set -euo pipefail
cd "$1"
if grep -q '^RF_PG_BLOG_DSN=' .env; then echo "đã có RF_PG_BLOG_DSN trong .env — bỏ qua"; exit 0; fi
P=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')
docker exec -i postgres psql -U admin -v ON_ERROR_STOP=1 -q -d rainfall <<SQL
CREATE ROLE rf_blog LOGIN PASSWORD '$P';
GRANT CONNECT ON DATABASE rainfall TO rf_blog;
SQL
echo "RF_PG_BLOG_DSN=postgresql://rf_blog:$P@localhost:5432/rainfall" >> .env
echo "đã tạo role rf_blog; quyền trên blog.post cấp ở sql/blog.sql (lần đồng bộ kế tiếp)"
EOF
    ;;
  install-schedule)
    lines="*/15 * * * * $(cycle_cmd) # rainfall
7 * * * * cd $DIR && flock -n /tmp/rf-openmeteo.lock $PYRUN python -m rainfall.ingest.collect_openmeteo_live --kafka >> data/logs/openmeteo.log 2>&1 # rainfall
12 * * * * cd $DIR && flock -n /tmp/rf-nea-fcst.lock $PYRUN python -m rainfall.ingest.collect_nea_forecast --kafka >> data/logs/nea_forecast.log 2>&1 # rainfall
20 0 * * * cd $DIR && flock -n /tmp/rf-prevruns.lock $PYRUN python -m rainfall.ingest.refresh_previous_runs >> data/logs/prevruns.log 2>&1 # rainfall
30 22 * * * cd $DIR && flock -n /tmp/rf-history.lock $PYRUN python -m rainfall.batch.build_history_stats >> data/logs/history.log 2>&1 # rainfall
45 22 * * * cd $DIR && flock -n /tmp/rf-blog.lock $PYRUN python -m rainfall.batch.build_blog_posts >> data/logs/blog.log 2>&1 # rainfall
5 3 * * * cd $DIR && flock -w 600 /tmp/rf-blog.lock $PYRUN python -m rainfall.serving.region_forecast >> data/logs/region.log 2>&1 # rainfall
10 3 * * * cd $DIR && flock -w 600 /tmp/rf-blog.lock $PYRUN python -m rainfall.batch.build_blog_posts --only outlook >> data/logs/blog.log 2>&1 # rainfall
0 4,16 * * * cd $DIR && mkdir -p data/logs && { date -u; flock -w 1800 $LOCK sudo -n /usr/local/sbin/reboot-co-bao.sh || echo \"reboot lỗi, mã \$?\"; } >> data/logs/reboot.log 2>&1 # rainfall
40 */3 * * * cd $DIR && flock -n /tmp/rf-vn-ogimet.lock $PYRUN python -m rainfall.vn.ingest_ogimet --kafka >> data/logs/vn_ogimet.log 2>&1 # rainfall
30 13 * * * cd $DIR && flock -w 1800 $LOCK $PYRUN python -m rainfall.vn.serve_forecast >> data/logs/vn_forecast.log 2>&1 # rainfall
@reboot sleep 240 && cd $DIR && mkdir -p data/logs && flock -n /tmp/rf-recover.lock $PYRUN python -m rainfall.ingest.recover_gap >> data/logs/recover.log 2>&1 # rainfall
30 3 * * 0 cd $DIR/data/logs && for f in cycle.log sync.log openmeteo.log nea_forecast.log history.log prevruns.log blog.log recover.log reboot.log region.log vn_ogimet.log vn_forecast.log; do [ -f \$f ] && tail -n 20000 \$f > \$f.tmp && mv \$f.tmp \$f; done # rainfall"
    ssh "$HOST" "{ crontab -l 2>/dev/null | grep -v '# rainfall\$' || true; cat; } | crontab - && crontab -l | grep '# rainfall'" <<< "$lines" ;;
  uninstall-schedule)
    ssh "$HOST" "crontab -l 2>/dev/null | grep -v '# rainfall\$' | crontab - ; echo 'đã gỡ các dòng # rainfall'" ;;
  status)
    ssh "$HOST" bash -s -- "$DIR" <<'EOF'
cd "$1"
echo "== cron";   crontab -l 2>/dev/null | grep '# rainfall' | cut -c1-90 || echo "(chưa cài)"
echo "== chu kỳ gần nhất"
python3 - data/logs/cycle.jsonl <<'PY' || echo "(chưa có)"
import json, sys
from datetime import datetime, timezone
rows = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8").read().splitlines()[-3:] if l.strip()]
for r in rows:
    steps = " ".join("%s:%s" % (k, v.get("records", v.get("forecasts_new", v.get("error", "")))) for k, v in r["steps"].items())
    print(r["started"], r["status"], "%ss" % r["seconds"], steps)
age = (datetime.now(timezone.utc) - datetime.fromisoformat(rows[-1]["started"])).total_seconds() / 60
print("chu kỳ cuối cách đây %.0f phút%s" % (age, "  ⚠ QUÁ 45 PHÚT" if age > 45 else ""))
PY
echo "== đồng bộ Postgres"; tail -n 1 data/logs/sync.log 2>/dev/null || echo "(chưa có)"
echo "== producer NEA"; docker ps --filter name=rf-nea-producer --format '{{.Status}}'; docker logs --tail 2 rf-nea-producer 2>&1 | cut -c1-150
echo "== offset Kafka"; docker exec rf-kafka /opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server localhost:19092 2>/dev/null | tr '\n' ' '; echo
echo "== RAM"; docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' | grep rf-
EOF
    ;;
  dashboard|dashboard-stop)
                  echo "Dashboard Streamlit đã lưu trữ ở archive/streamlit_dashboard/; giao diện hiện tại là web (ops/remote.sh build-web)." >&2
                  exit 1 ;;
  tunnel)         echo "Kafka → localhost:9092 (Ctrl+C để đóng)"
                  ssh -N -L 9092:localhost:9092 "$HOST" ;;
  *)              sed -n '2,25p' "${BASH_SOURCE[0]}"; exit 1 ;;
esac
