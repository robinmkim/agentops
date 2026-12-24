#!/usr/bin/env bash
# Demo page and API on http://127.0.0.1:8000
set -euo pipefail
cd "$(dirname "$0")/.."
# Docker has to be running. On a Mac, open Docker Desktop if it is not, and wait up to two minutes.
if ! docker info >/dev/null 2>&1; then
  if [ "$(uname)" = Darwin ] && open -a Docker 2>/dev/null; then
    echo "Docker is not running. Opening Docker Desktop..."
    for _ in $(seq 60); do docker info >/dev/null 2>&1 && break; sleep 2; done
  fi
  docker info >/dev/null 2>&1 || { echo "Docker is not running. Start it, then run this again." >&2; exit 1; }
fi
docker compose up -d --wait db
exec .venv/bin/agentops serve --port "${APP_PORT:-8000}"
