#!/usr/bin/env bash
# Seed a shared deployment's demo content (docs/DEPLOYMENT.md §5):
#   1. SEC EDGAR: download the ticker map, then ingest the companies in demo-companies.txt.
#      Real, public SEC filings. Needs SEC_USER_AGENT (your own contact address) in deploy/.env
#      and outbound access to sec.gov and data.sec.gov.
#   2. The demo portfolio: invented DEMO-* securities with prices FinSight generates
#      (SYNTHETIC, not market data). No network access needed.
#
# Usage, from the repository root on the server:
#   deploy/seed-demo.sh              # both steps
#   deploy/seed-demo.sh --skip-sec   # only the synthetic demo portfolio
#
# Without SEC_USER_AGENT the SEC step stops with a configuration error (exit 3) before any
# request is made; nothing is invented in its place.
set -euo pipefail
cd "$(dirname "$0")"
COMPOSE=(docker compose --env-file .env -f docker-compose.prod.yml)
cli() { "${COMPOSE[@]}" exec -T api python -m app.cli "$@"; }

skip_sec=false
for arg in "$@"; do
  case "$arg" in
    --skip-sec) skip_sec=true ;;
    *) echo "Unknown option: $arg" >&2; exit 2 ;;
  esac
done

if [[ "$skip_sec" == false ]]; then
  tickers=()
  while read -r line; do
    line="${line%%#*}"
    line="${line//[[:space:]]/}"
    [[ -n "$line" ]] && tickers+=(--ticker "$line")
  done < demo-companies.txt
  echo "== SEC EDGAR: ticker map"
  cli sec refresh-tickers
  echo "== SEC EDGAR: ${#tickers[@]} arguments from demo-companies.txt"
  # Exit 4 means some companies were only partly ingested; the run records say which.
  cli sec ingest "${tickers[@]}" || code=$?
  if [[ "${code:-0}" -ne 0 && "${code:-0}" -ne 4 ]]; then
    echo "SEC ingestion failed (exit ${code}); the demo portfolio was not seeded." >&2
    exit "$code"
  fi
fi

echo "== Demo portfolio (SYNTHETIC prices)"
cli demo seed --replace
