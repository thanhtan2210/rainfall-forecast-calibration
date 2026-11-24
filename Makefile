# Lệnh hay dùng (Linux/macOS/Git Bash có make). PY mặc định là python của .venv.
PY ?= $(if $(wildcard .venv/Scripts/python.exe),.venv/Scripts/python.exe,.venv/bin/python)

.PHONY: test test-all lint build status cycle verify

test:        ## pytest nhanh (~10 s)
	$(PY) -m pytest -q
test-all:    ## gồm cả kiểm thử chậm
	$(PY) -m pytest -q -m ""
lint:
	$(PY) -m ruff check src tests
build:       ## build image trên server từ code local
	ops/remote.sh build
status:
	ops/remote.sh status
cycle:
	ops/remote.sh cycle
verify:      ## bộ kiểm chứng chính trên server
	ops/remote.sh py verify.verify_gold
	ops/remote.sh py verify.verify_postgres
	ops/remote.sh py verify.verify_model_versions --start 2026-11-01 --end 2026-11-21
