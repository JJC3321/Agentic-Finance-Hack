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
	$(VENV)/bin/python -m uvicorn app:app --host $(HOST) --port $(PORT)

demo: setup
	@if [ -f frontend/package-lock.json ]; then cd frontend && npm ci --no-audit --no-fund && npm run build; fi
	$(VENV)/bin/python -m demo --host $(HOST) --port $(PORT)

seed: setup
	$(VENV)/bin/python -m seed.demo

vector-index: setup
	$(VENV)/bin/python -m seed.vector_index

test: setup
	$(VENV)/bin/python -m pytest -q
