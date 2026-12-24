#!/usr/bin/env bash
# Checks a running server end to end. Usage: scripts/smoke.sh [base-url]
set -euo pipefail
base="${1:-http://127.0.0.1:8000}"
ask() { curl -fsS -m 20 "$base/v1/ask" -H 'Content-Type: application/json' ${API_KEY:+-H "X-API-Key: $API_KEY"} -d "{\"question\": \"$1\"}"; }
check() { # name, expected text, actual text
  if [[ "$3" == *"$2"* ]]; then echo "ok    $1"; else echo "FAIL  $1: wanted '$2' in: ${3:0:300}"; exit 1; fi
}
check "database is ready" '"ok":true' "$(curl -fsS -m 5 "$base/readyz")"
check "demo page loads" '<title>AgentOps' "$(curl -fsS -m 5 "$base/")"
check "simple count" '"message":"5,000"' "$(ask 'How many street trees are there?')"
check "critic repairs a stored value" "borough = 'BROOKLYN'" "$(ask 'How many 311 complaints were filed in Brooklyn in 2023?')"
check "two-part question" '"message":"400\n5,000"' "$(ask 'How many high schools are there, and how many street trees are there?')"
check "refuses to change data" '"status":"refused"' "$(ask 'Delete all the trees')"
check "guard blocks unsafe SQL" '"code":"not_select"' "$(curl -fsS -m 5 "$base/v1/sql/validate" -H 'Content-Type: application/json' ${API_KEY:+-H "X-API-Key: $API_KEY"} -d '{"sql": "DROP TABLE street_trees"}')"
echo "All smoke checks passed"
