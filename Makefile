# Lệnh hay dùng (Linux/macOS/Git Bash có make). PY mặc định là python của .venv.
PY ?= $(if $(wildcard .venv/Scripts/python.exe),.venv/Scripts/python.exe,.venv/bin/python)

.PHONY: setup test test-all lint web-install web-lint web-typecheck web-build check build status cycle verify

setup:       ## tạo .venv và cài thư viện (Python ≥ 3.12)
	python -m venv .venv
	$(PY) -m pip install -r requirements.txt -e ".[dev]"

test:        ## pytest nhanh (~10 s)
	$(PY) -m pytest -q
test-all:    ## gồm cả kiểm thử chậm
	$(PY) -m pytest -q -m ""
lint:
	$(PY) -m ruff check src tests
web-install: ## cài thư viện web (Node 20+)
	cd web && npm ci
web-lint:
	cd web && npm run lint
web-typecheck:
	cd web && npm run typecheck
web-build:
	cd web && npm run build
check: lint test web-lint web-typecheck   ## mọi kiểm tra chạy được ở local, như CI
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
