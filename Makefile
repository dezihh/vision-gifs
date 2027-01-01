.DEFAULT_GOAL := help

COVERAGE_XML ?= coverage.xml
DIFF_BASE ?= origin/main
PIP_AUDIT_IGNORES ?= .github/pip-audit-ignores.txt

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

audit: ## Audit pinned Python dependencies including transitive ones
	pip-audit --progress-spinner off -r requirements_test.txt $$(awk '!/^#/ && NF {printf "--ignore-vuln %s ", $$1}' $(PIP_AUDIT_IGNORES))

coverage: ## Run tests with coverage and diff coverage
	pytest -q -o cache_dir=/tmp/pytest_cache --cov=custom_components/vision_gifs --cov-report=term-missing --cov-report=xml:$(COVERAGE_XML) --cov-fail-under=90
	git rev-parse --verify $(DIFF_BASE) >/dev/null
	diff-cover $(COVERAGE_XML) --compare-branch=$(DIFF_BASE) --fail-under=90

gates-fast: lint typecheck test ## Run fast quality gates

gates-full: lint typecheck dead-code cycles audit coverage ## Run full quality gates
