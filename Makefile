PYTHON ?= python3
VENV ?= .venv
HOST ?= 127.0.0.1
PORT ?= 8000

.PHONY: setup run seed test

setup: $(VENV)/.ready

$(VENV)/.ready: requirements.txt
	$(PYTHON) -m venv $(VENV)
	$(VENV)/bin/python -m pip install -r requirements.txt
	touch $@

run: setup
	$(VENV)/bin/python -m uvicorn app:app --host $(HOST) --port $(PORT)

seed: setup
	$(VENV)/bin/python -m seed.demo

test: setup
	$(VENV)/bin/python -m pytest -q
