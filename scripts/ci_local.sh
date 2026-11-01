#!/usr/bin/env bash
# Run the GitHub Actions CI checks locally before pushing (CI minutes are scarce).
# Usage: scripts/ci_local.sh [--fast]   (--fast skips the unit and acceptance suites)
# Integration tests that need PostgreSQL skip unless TEST_DATABASE_URL is set.
set -euo pipefail
cd "$(dirname "$0")/.."

step() { printf '\n== %s\n' "$*"; }

step "compileall";  uv run python -m compileall -q src tests main.py
step "ruff";        uv run ruff check .
step "mypy";        uv run mypy src/brain_research main.py
step "integration"; uv run pytest tests/integration -q -p no:cacheprovider
if [[ "${1:-}" != "--fast" ]]; then
  step "unit";       uv run pytest tests/unit -m "not slow and not live" -n auto -q -p no:cacheprovider
  step "acceptance"; uv run pytest tests/acceptance -q -p no:cacheprovider
fi
printf '\nCI checks passed locally.\n'
