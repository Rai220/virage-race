export MODAL_PROFILE ?= rai220
PY = .venv/bin/python

.PHONY: setup check test local provision backup deploy

setup:
	uv sync --locked --python 3.12 --group deploy

check:
	uv lock --check
	uv export --locked --no-default-groups --no-hashes --no-emit-project --no-header --format requirements-txt | diff - requirements.txt
	.venv/bin/ruff check server ops tests modal_app.py
	.venv/bin/ruff format --check server ops tests modal_app.py
	node --check archive.js
	node --check admin/admin.js
	node --check api-config.js
	git diff --check

test:
	$(PY) -m pytest -q

local:
	$(PY) -m ops.local

provision:
	$(PY) -m ops.vault setup

backup:
	$(PY) -m ops.vault backup

deploy: check
	.venv/bin/modal deploy --strategy recreate modal_app.py
