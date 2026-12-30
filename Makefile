.PHONY: help install check lint format format-check typecheck test lock-check fix tunnel tunnel-check tunnel-demo tunnel-drafts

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
	@echo "  make tunnel       Start a private read-only ChatGPT tunnel"
	@echo "  make tunnel-drafts Start an owner-approved ChatGPT draft session"
	@echo "  make tunnel-check Check read-only settings and tunnel configuration"
	@echo "  make tunnel-demo  Start a tunnel with synthetic Blogger data"

install:
	uv sync

lint:
	uv run ruff check .

format:
	uv run ruff format .

format-check:
	uv run ruff format --check .

typecheck:
	uv run mypy src scripts/start_tunnel.py

test:
	uv run pytest

lock-check:
	uv lock --check

check: lock-check lint format-check typecheck test
	@echo "All quality checks passed."

fix:
	uv run ruff check . --fix
	uv run ruff format .

tunnel:
	uv run python scripts/start_tunnel.py

tunnel-check:
	uv run python scripts/start_tunnel.py --check

tunnel-demo:
	uv run python scripts/start_tunnel.py --demo

tunnel-drafts:
	uv run python scripts/start_tunnel.py --drafts
