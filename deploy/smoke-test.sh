#!/usr/bin/env bash
# Check a running shared deployment from the outside (docs/DEPLOYMENT.md §8): HTTPS, security
# headers, what is public and what is refused. Read-only: it creates nothing.
#
#   deploy/smoke-test.sh https://finsight.example.org
#   deploy/smoke-test.sh https://localhost --insecure   # a local test with Caddy's own CA
set -euo pipefail
base="${1:?usage: deploy/smoke-test.sh BASE_URL [--insecure]}"
curl_opts=(--silent --show-error --max-time 20)
[[ "${2:-}" == "--insecure" ]] && curl_opts+=(--insecure)
failures=0

check() {  # name, expected, actual
  if [[ "$2" == "$3" ]]; then
    echo "ok    $1"
  else
    echo "FAIL  $1: expected '$2', got '$3'"
    failures=$((failures + 1))
  fi
}
status() { curl "${curl_opts[@]}" -o /dev/null -w '%{http_code}' "$@"; }
header() {  # url, header name
  curl "${curl_opts[@]}" -o /dev/null -D - "$1" | tr -d '\r' \
    | awk -v name="$(echo "$2" | tr '[:upper:]' '[:lower:]')" -F': ' 'tolower($1) == name { print $2 }'
}

check "web app" 200 "$(status "$base/")"
check "API health" 200 "$(status "$base/api/v1/health")"
check "database health" 200 "$(status "$base/api/v1/health/database")"
check "HSTS" "max-age=31536000; includeSubDomains" "$(header "$base/" Strict-Transport-Security)"
check "page framing refused" DENY "$(header "$base/" X-Frame-Options)"
check "API CSP" "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'" \
  "$(header "$base/api/v1/health" Content-Security-Policy)"
check "no Swagger UI" 404 "$(status "$base/api/v1/docs")"
check "public SEC data" 200 "$(status "$base/api/v1/companies")"
check "portfolio writes refused" 403 \
  "$(status -X POST -H 'Content-Type: application/json' -d '{"name":"x"}' "$base/api/v1/portfolios")"
check "price imports refused" 403 \
  "$(status -X POST -H 'Content-Type: application/json' -d '{}' "$base/api/v1/prices/imports")"
check "securities list refused" 403 "$(status "$base/api/v1/securities")"
check "a private portfolio id refused" 403 "$(status "$base/api/v1/portfolios/999999")"
check "cross-origin write preflight refused" 400 "$(status -X OPTIONS \
  -H 'Origin: https://attacker.invalid' -H 'Access-Control-Request-Method: POST' \
  "$base/api/v1/reports")"

listing="$(curl "${curl_opts[@]}" "$base/api/v1/portfolios")"
check "portfolio list is read-only" true \
  "$(python3 -c 'import json,sys; print(str(json.load(sys.stdin)["read_only"]).lower())' <<<"$listing")"
demo_id="$(python3 -c 'import json,sys; i=json.load(sys.stdin)["items"]; print(i[0]["id"] if i else "")' <<<"$listing")"
if [[ -n "$demo_id" ]]; then
  check "demo holdings" 200 "$(status "$base/api/v1/portfolios/$demo_id/holdings")"
  check "demo risk" 200 "$(status "$base/api/v1/risk/portfolios/$demo_id")"
else
  echo "note  no demo portfolio: run deploy/seed-demo.sh"
fi

if ((failures)); then
  echo "$failures check(s) failed"
  exit 1
fi
echo "all checks passed"
