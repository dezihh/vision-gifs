.DEFAULT_GOAL := help

COVERAGE_XML ?= coverage.xml
DIFF_BASE ?= origin/main

.PHONY: help lint typecheck test dead-code cycles audit coverage gates-fast gates-full

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-12s %s\n", $$1, $$2}'

lint: ## Run ruff checks
	ruff check .
	ruff format --check .

typecheck: ## Run mypy type checks
	mypy custom_components/vision_gifs

test: ## Run the test suite
	pytest -q -o cache_dir=/tmp/pytest_cache

dead-code: ## Scan for dead Python code
	vulture custom_components/vision_gifs --min-confidence 80

cycles: ## Check for import cycles and duplicate code
	pylint --disable=all --enable=cyclic-import,duplicate-code custom_components/vision_gifs

audit: ## Audit pinned Python dependencies
	pip-audit --progress-spinner off --no-deps --disable-pip -r requirements_test.txt

coverage: ## Run tests with coverage and diff coverage
	pytest -q -o cache_dir=/tmp/pytest_cache --cov=custom_components/vision_gifs --cov-report=term-missing --cov-report=xml:$(COVERAGE_XML) --cov-fail-under=90
	@if ! git rev-parse --verify --quiet $(DIFF_BASE) >/dev/null; then \
		echo "Base $(DIFF_BASE) not found; skipping diff-cover"; \
	elif git diff --quiet $(DIFF_BASE)...HEAD; then \
		echo "No committed diff against $(DIFF_BASE); skipping diff-cover"; \
	else \
		diff-cover $(COVERAGE_XML) --compare-branch=$(DIFF_BASE) --fail-under=90; \
	fi

gates-fast: lint typecheck test ## Run fast quality gates

gates-full: lint typecheck dead-code cycles audit coverage ## Run full quality gates
