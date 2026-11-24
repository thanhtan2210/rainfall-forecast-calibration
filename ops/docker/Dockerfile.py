# Image Python cho producer, collector, backfill, train, verify, đồng bộ Postgres, dashboard.
# Package rainfall ở /app/src (PYTHONPATH); /app là ROOT (rainfall.common.paths): data/ và models/ mount từ server
# (docker-compose.yml), config/, docs/, sql/ nằm trong image. Python 3.12 vì numpy==2.5.4 cần >= 3.12 (requirements.txt).
# Chạy: python -m rainfall.<nhóm>.<module> (ops/remote.sh py ...).
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY src/ /app/src/
COPY config/ /app/config/
COPY docs/ /app/docs/
COPY sql/ /app/sql/
ENV HOME=/tmp PYTHONUNBUFFERED=1 MPLCONFIGDIR=/tmp/mpl PYTHONPATH=/app/src RF_ROOT=/app
