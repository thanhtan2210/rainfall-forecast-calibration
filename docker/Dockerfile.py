# Image Python cho các script chạy "trên host" (producer, backfill, train, verify, dashboard).
# Code ở /app (ROOT của mọi script), dữ liệu mount vào /app/data và /app/models từ server (docker-compose.yml).
# Python 3.12 vì numpy==2.5.4 cần >= 3.12 (requirements.txt).
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY scripts/ /app/scripts/
COPY config/ /app/config/
COPY docs/ /app/docs/
COPY sql/ /app/sql/
ENV HOME=/tmp PYTHONUNBUFFERED=1 MPLCONFIGDIR=/tmp/mpl
