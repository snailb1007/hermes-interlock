PY ?= python3
MODULES := role-guard worktree-gate batch-integrate kanban-ops

.PHONY: help test lint fmt check validate

help:
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "%-10s %s\n", $$1, $$2}'

test: ## run pytest for every module
	$(PY) -m pytest -q

lint: ## ruff check
	$(PY) -m ruff check .

fmt: ## ruff format (writes files)
	$(PY) -m ruff format .

check: lint ## lint + format check + tests, run before committing
	$(PY) -m ruff format --check .
	$(PY) -m pytest -q

validate: ## hermes plugins validate for each module
	@for m in $(MODULES); do \
		echo "== $$m"; \
		hermes plugins validate ./$$m || exit 1; \
	done
