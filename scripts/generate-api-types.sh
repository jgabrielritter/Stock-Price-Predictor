#!/usr/bin/env bash
# Regenerate the API contract artefacts from the FastAPI app:
#   frontend/lib/api/openapi.json  (OpenAPI document)
#   frontend/lib/api/schema.d.ts   (TypeScript types via openapi-typescript)
# CI runs this and fails if the committed files differ (contract drift).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
(cd "$ROOT/backend" && uv run --frozen python -m app.scripts.export_openapi "$ROOT/frontend/lib/api/openapi.json")
(cd "$ROOT/frontend" && npm run --silent api:types)
echo "API types regenerated."
