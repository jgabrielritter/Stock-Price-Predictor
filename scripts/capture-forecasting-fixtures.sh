#!/usr/bin/env bash
# Capture forecast-run responses for the frontend unit tests from a local API serving the
# SYNTHETIC fixtures (seeded with backend/tests/e2e_seed.py, FINSIGHT_ENV=development or test).
# The runs are created with fixed as-of dates, saved, then deleted again. The files are
# synthetic test data, never company or market data.
# Usage: API=http://localhost:8000 ./scripts/capture-forecasting-fixtures.sh
set -euo pipefail
API="${API:-http://localhost:8000}/api/v1"
OUT="$(cd "$(dirname "$0")/.." && pwd)/frontend/tests/fixtures/forecasting"
mkdir -p "$OUT"
# Run ids and timestamps differ on every capture; they are pinned so the files are stable.
NORMALIZE='
import json, sys
run = json.load(sys.stdin)
run["id"] = int(sys.argv[1])
run["created_at"] = "2026-01-01T00:00:00Z"
json.dump(run, sys.stdout, indent=1, ensure_ascii=False)
print()
'
capture() {
  local body="$1" file="$2" pinned_id="$3" id
  curl -sf -X POST "$API/forecasts/runs" -H 'Content-Type: application/json' -d "$body" > "$OUT/.raw.json"
  id=$(python3 -c "import json; print(json.load(open('$OUT/.raw.json'))['id'])")
  python3 -c "$NORMALIZE" "$pinned_id" < "$OUT/.raw.json" > "$OUT/$file"
  curl -sf -X DELETE "$API/forecasts/runs/$id" > /dev/null
  rm -f "$OUT/.raw.json"
}
capture '{"target":"revenue","cik":"9990000004","model":"holt_winters","horizon":4,"as_of":"2024-03-01"}' \
  SYNTHETIC_retail_revenue_holt_winters.json 1
capture '{"target":"log_return","symbol":"SYNTH-TREND","model":"ridge_momentum","horizon":21,"as_of":"2024-07-01"}' \
  SYNTHETIC_trend_return_ridge_momentum.json 2
echo "Captured into $OUT"
