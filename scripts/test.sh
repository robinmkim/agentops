#!/usr/bin/env bash
# Lint, label check and tests. The three are independent, so they run at the same time.
set -uo pipefail
cd "$(dirname "$0")/.."
docker compose up -d --wait db || exit 1
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
.venv/bin/ruff check . >"$tmp/lint" 2>&1 & lint=$!
.venv/bin/python eval/check_labels.py >"$tmp/labels" 2>&1 & labels=$!
.venv/bin/pytest -q --cov=agentops --cov-report=term >"$tmp/pytest" 2>&1 & tests=$!
code=0
for job in lint:$lint labels:$labels pytest:$tests; do
  if wait "${job#*:}"; then echo "== ${job%%:*} passed"; else echo "== ${job%%:*} FAILED"; code=1; fi
  cat "$tmp/${job%%:*}"
done
exit $code
