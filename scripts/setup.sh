#!/usr/bin/env bash
# Creates .venv and .env, starts PostgreSQL and loads the fixtures. Safe to run again.
set -euo pipefail
cd "$(dirname "$0")/.."

PY="${PYTHON:-}"
if [ -z "$PY" ]; then
  for c in python3.12 python3.13 python3.11 python3; do
    if command -v "$c" >/dev/null && "$c" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then PY="$c"; break; fi
  done
fi
[ -n "$PY" ] || { echo "Python 3.11 or newer is required" >&2; exit 1; }
[ -d .venv ] || "$PY" -m venv .venv
if [ -f requirements.lock ]; then
  .venv/bin/pip install -q -r requirements.lock
  .venv/bin/pip install -q --no-deps -e .
else
  .venv/bin/pip install -q -e '.[dev,anthropic]'
fi

if [ ! -f .env ]; then
  umask 077
  owner="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(24))')"
  reader="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(24))')"
  sed -e "s|^DB_OWNER_PASSWORD=.*|DB_OWNER_PASSWORD=$owner|" \
      -e "s|^DB_READER_PASSWORD=.*|DB_READER_PASSWORD=$reader|" .env.example > .env
  echo "Created .env with random local passwords"
fi

docker info >/dev/null 2>&1 || { echo "Docker is not running. Start Docker Desktop, then run this again." >&2; exit 1; }
docker compose up -d --wait db
.venv/bin/python -m agentops.seed
