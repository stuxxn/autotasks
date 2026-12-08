#!/usr/bin/env bash
# Run all code-quality checks: formatting, linting, type checks.
# Stops at the first failure.
set -euo pipefail

cd "$(dirname "$0")"

echo "==> ruff format --check"
uv run ruff format --check .

echo "==> ruff check"
uv run ruff check .

echo "==> mypy"
uv run mypy

echo "All checks passed."
