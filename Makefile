
.PHONY: help install check lint format format-check typecheck test lock-check fix

help:
	@echo "Available commands:"
	@echo "  make install      Install dependencies"
	@echo "  make check        Run all quality checks"
	@echo "  make lint         Run Ruff linting"
	@echo "  make format       Format source code"
	@echo "  make format-check Check code formatting"
	@echo "  make typecheck    Run mypy"
	@echo "  make test         Run automated tests"
	@echo "  make lock-check   Verify dependency lockfile"
	@echo "  make fix          Fix lint and formatting issues"

install:
	uv sync

lint:
	uv run ruff check .

format:
	uv run ruff format .

format-check:
	uv run ruff format --check .

typecheck:
	uv run mypy src

test:
	uv run pytest

lock-check:
	uv lock --check

check: lock-check lint format-check typecheck test
	@echo "All quality checks passed."

fix:
	uv run ruff check . --fix
	uv run ruff format .
