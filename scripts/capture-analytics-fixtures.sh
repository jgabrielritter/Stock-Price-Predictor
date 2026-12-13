#!/usr/bin/env bash
# Capture API responses for the frontend unit tests from an API serving the SYNTHETIC SEC
# fixtures (seeded with backend/tests/e2e_seed.py). The captured files are synthetic test data,
# never company data. Usage: API=http://localhost:8000 ./scripts/capture-analytics-fixtures.sh
set -euo pipefail
API="${API:-http://localhost:8000}/api/v1"
OUT="$(cd "$(dirname "$0")/.." && pwd)/frontend/tests/fixtures/analytics"
DEVICES=9990000001
INDUSTRIAL=9990000002
mkdir -p "$OUT"
# Ingestion timestamps (*_at) differ on every seed; they are pinned so the files are stable.
NORMALIZE='
import json, sys
def pin(node):
    if isinstance(node, dict):
        return {k: ("2026-01-01T00:00:00Z" if k.endswith("_at") and isinstance(v, str) else pin(v)) for k, v in node.items()}
    if isinstance(node, list):
        return [pin(item) for item in node]
    return node
json.dump(pin(json.load(sys.stdin)), sys.stdout, indent=1, ensure_ascii=False)
print()
'
get() { curl -sf "$API$1" | python3 -c "$NORMALIZE" > "$OUT/$2"; }
get "/companies/$DEVICES/statements/income_statement?view=annual" SYNTHETIC_devices_income_annual.json
get "/companies/$DEVICES/statements/income_statement?view=ttm" SYNTHETIC_devices_income_ttm.json
get "/companies/$DEVICES/metrics?view=annual" SYNTHETIC_devices_metrics_annual.json
get "/comparisons?ciks=$DEVICES,$INDUSTRIAL&view=annual" SYNTHETIC_comparison_annual.json
REVENUE_FACT=$(python3 -c "import json; t=json.load(open('$OUT/SYNTHETIC_devices_income_annual.json')); print(next(r for r in t['rows'] if r['line_item']['metric'] == 'revenue')['cells'][-1]['fact_ids'][0])")
get "/companies/$DEVICES/facts/$REVENUE_FACT/source" SYNTHETIC_devices_revenue_fy2024_source.json
get "/metrics/definitions" metric_definitions.json
echo "Captured into $OUT"
