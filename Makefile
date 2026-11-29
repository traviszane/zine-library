PYTHON ?= python3
VENV   := .venv
PY     := $(VENV)/bin/python

.PHONY: setup test collect daily summary build serve preview mcp eval clean

setup: ## Create .venv, install the project and dev tools, enable the pre-commit test hook
	@$(PYTHON) -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "Python 3.11+ required")'
	$(PYTHON) -m venv $(VENV)
	$(PY) -m pip install --quiet --upgrade pip
	$(PY) -m pip install --quiet -e ".[dev]"
	@if [ -d .git ]; then git config core.hooksPath .githooks && echo "Pre-commit hook enabled (runs make test)."; fi
	@[ -f .env ] || echo "Tip: cp .env.example .env and add GEMINI_API_KEY for real AI calls."

test: ## Run all tests (offline)
	$(PY) -m pytest

collect: ## Find and catalog zines on the Internet Archive (incremental)
	$(PY) -m zines.cli collect

daily: ## Read + translate up to 4 zines (provider from config.toml or APP_PROVIDER)
	$(PY) -m zines.cli daily

summary: ## Print the weekly pull request body (zines not yet on origin/main)
	$(PY) -m zines.cli summary --base origin/main

build: ## Build the site and JSON feed into _site/
	$(PY) -m zines.cli build

serve: build ## Build, then serve _site/ at http://localhost:8000
	$(PY) -m zines.cli serve

preview: ## Local review: build including held zines (marked), serve at http://localhost:8000
	$(PY) -m zines.cli build --preview
	$(PY) -m zines.cli serve

mcp: ## Start the MCP server on stdio
	$(PY) -m zines.mcp_server

eval: ## Score outputs against evals/examples.jsonl
	$(PY) evals/run_eval.py

clean:
	rm -rf $(VENV) .pytest_cache src/*.egg-info _site
