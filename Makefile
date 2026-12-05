PYTHON ?= python3
VENV ?= .venv
HOST ?= 127.0.0.1
PORT ?= 8000

.PHONY: setup run demo seed vector-index test

setup: $(VENV)/.ready

$(VENV)/.ready: requirements.txt
	$(PYTHON) -m venv $(VENV)
	$(VENV)/bin/python -m pip install -r requirements.txt
	touch $@

run: setup
	$(VENV)/bin/python -m uvicorn app:app --host $(HOST) --port $(PORT) --no-proxy-headers

$(VENV)/.sandbox-ready: $(VENV)/.ready sandbox/requirements.txt
	$(VENV)/bin/python -m pip install -r sandbox/requirements.txt
	touch $@

demo: $(VENV)/.sandbox-ready
	@if [ -f frontend/package-lock.json ]; then \
		if ! command -v node >/dev/null || ! node -e 'process.exit(Number(process.versions.node.split(".")[0]) >= 20 ? 0 : 1)' || ! command -v npm >/dev/null; then \
			echo 'AR Siege needs Node.js 20+ and npm for the dashboard. Install Node.js 20+ (e.g. nvm install 22 && nvm use 22), then rerun make demo.' >&2; exit 1; \
		fi; \
		cd frontend && npm ci --no-audit --no-fund && npm run build; \
	fi
	$(VENV)/bin/python -m demo --host $(HOST) --port $(PORT)

seed: setup
	$(VENV)/bin/python -m seed.demo

vector-index: setup
	$(VENV)/bin/python -m seed.vector_index

test: setup
	$(VENV)/bin/python -m pytest -q
