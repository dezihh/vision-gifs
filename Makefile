.DEFAULT_GOAL := help

.PHONY: help lint test gates-fast gates-full

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-12s %s\n", $$1, $$2}'

lint: ## Run ruff checks
	ruff check .
	ruff format --check .

test: ## Run the test suite
	pytest -q -o cache_dir=/tmp/pytest_cache

gates-fast: lint test ## Run fast quality gates

gates-full: ## Run full quality gates with coverage
	ruff check .
	ruff format --check .
	pytest -q -o cache_dir=/tmp/pytest_cache --cov=custom_components/vision_gifs --cov-report=term-missing --cov-fail-under=90
