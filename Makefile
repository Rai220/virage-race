PY = .venv/bin/python

.PHONY: setup check test local backup image status deploy health

setup:
	uv sync --locked --python 3.12 --group deploy

check:
	uv lock --check
	uv export --locked --no-default-groups --no-hashes --no-emit-project --no-header --format requirements-txt | diff - requirements.txt
	.venv/bin/ruff check server ops tests
	.venv/bin/ruff format --check server ops tests
	node --check race-rules.js
	node --check local-archive.js
	node --check admin/admin.js
	node --check admin/reports.js
	git diff --check

test:
	$(PY) -m pytest -q

local:
	$(PY) -m ops.local

backup:
	$(PY) -m ops.vault backup

image: check
	podman build --platform linux/amd64 --format docker --tag localhost/virage-race:cloud .

status:
	$(PY) -m ops.deploy

deploy: test image
	$(PY) -m ops.deploy --publish
	$(MAKE) health

health:
	$(PY) -m ops.health
