PYTHON ?= python
DATA_DIR ?= output/incoming
DATABASE ?= output/warehouse.db
REPORT ?= output/report.xlsx

.DEFAULT_GOAL := help
.PHONY: help install lint format typecheck test check demo dashboard docker-build clean

help: ## List available targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "} {printf "  %-14s %s\n", $$1, $$2}'

install: ## Install the package with dev and dashboard extras (editable)
	$(PYTHON) -m pip install --upgrade pip
	$(PYTHON) -m pip install -e ".[dev,dashboard]"

lint: ## Run ruff lint and format checks
	ruff check .
	ruff format --check .

format: ## Apply ruff fixes and formatting
	ruff check --fix .
	ruff format .

typecheck: ## Run mypy on src/
	mypy

test: ## Run the test suite with coverage
	pytest --cov --cov-report=term-missing

check: lint typecheck test ## Run every quality gate

demo: ## Generate monthly demo files, load them twice and show the audit trail
	reporting-engine generate-demo --monthly-dir $(DATA_DIR)
	reporting-engine run --source-dir $(DATA_DIR) --database $(DATABASE) --report $(REPORT)
	reporting-engine run --source-dir $(DATA_DIR) --database $(DATABASE) --report $(REPORT)
	reporting-engine audit --database $(DATABASE) --limit 5

dashboard: ## Serve the monitoring dashboard on http://localhost:5006
	REPORTING_DB=$(DATABASE) panel serve monitor.py --show

docker-build: ## Build the container image
	docker build -t automated-reporting-engine:local .

clean: ## Remove generated output and tool caches
	rm -rf output .pytest_cache .mypy_cache .ruff_cache .coverage coverage.xml htmlcov build dist src/*.egg-info
