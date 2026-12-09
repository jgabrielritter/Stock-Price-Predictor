# API Contracts — v1

Status: **Phase 1 implemented** (section 2). Sections 3 onward are **proposed** and will be finalised in their phases.

The authoritative contract is the OpenAPI document the API serves at `/api/v1/openapi.json` (interactive docs at `/api/v1/docs`). A copy is committed as `frontend/lib/api/openapi.json`, and the frontend's TypeScript types (`frontend/lib/api/schema.d.ts`) are generated from it. CI regenerates both and fails if they differ from the committed files, so the client cannot silently drift from the API.

## 1. Conventions

| Topic | Rule | Status |
|---|---|---|
| Base path | `/api/v1`. The frontend's `NEXT_PUBLIC_API_BASE_URL` is the API **origin** (e.g. `http://localhost:8000`); the generated paths already include `/api/v1`. | Implemented |
| Methods | Phase 1 is read-only: `GET` only. CORS allows `GET` from the `CORS_ORIGINS` allow-list. | Implemented |
| Identifiers | Path and query identifiers use strict patterns (e.g. `^[a-z0-9_]{1,64}$` for metric ids). Companies will be identified by **CIK** (10-digit, zero-padded; unpadded input accepted and padded) and securities by ticker resolved to an internal record. | Patterns implemented; CIK from Phase 3 |
| Dates | ISO 8601; timestamps in UTC with offset (`2026-12-09T20:43:29.237037Z`) | Implemented |
| Numbers | JSON numbers, unrounded. Ratios are fractions (`0.253`), never pre-multiplied percentages. | Applies from Phase 3 |
| Pagination | `?page=1&page_size=50` (page ≥ 1; `page_size` 1–200, default 50). Response: `{ "items": [...], "page": 1, "page_size": 50, "total": 0 }` | Implemented (`/pipeline/runs`) |
| Errors | `application/problem+json` (RFC 9457), see 1.1 | Implemented |
| Request IDs | Every response carries `X-Request-ID`. A client-supplied `X-Request-ID` matching `^[A-Za-z0-9._-]{1,64}$` is reused; anything else is replaced. The same id appears in problem bodies and in the API's JSON logs. | Implemented |
| Caching | `ETag` + `Cache-Control` on fundamentals (they change only on new filings) | Phase 3 |
| Rate limits | 429 problem+json with `Retry-After` on expensive endpoints | Phase 3 onward |

### 1.1 Errors

Every error except the database health check (which reports its state in its own schema, see 2.1) is a problem document:

```json
{
  "type": "urn:finsight:problem:not-found",
  "title": "Resource not found",
  "status": 404,
  "detail": "No metric is defined with id 'ebitda_margin'.",
  "instance": "/api/v1/metrics/definitions/ebitda_margin",
  "request_id": "2a4dcdac9963436fa4c1ad137a40c245"
}
```

`type` is a stable URN, `urn:finsight:problem:<slug>`. It is an identifier, not a link to resolve. Problem bodies never contain stack traces, SQL, connection strings or the rejected input value.

| Slug | Status | When |
|---|---|---|
| `validation-error` | 422 | A path or query parameter fails validation. The body adds `errors: [{ "loc": ["query", "page_size"], "msg": "...", "type": "less_than_equal" }]`. |
| `not-found` | 404 | Unknown route, or a well-formed id that does not exist |
| `method-not-allowed` | 405 | e.g. `POST` to a read-only endpoint |
| `database-not-configured` | 503 | `DATABASE_URL` is not set and the endpoint needs the database |
| `database-unavailable` | 503 | The database could not be reached or rejected the request |
| `internal-error` | 500 | Anything unexpected. Details are logged with the request id, not returned. |

## 2. Phase 1 endpoints (implemented)

| Method | Path | Purpose | Responses |
|---|---|---|---|
| GET | `/health` | API liveness and configuration status. Never touches the database. | 200 |
| GET | `/health/database` | Database connectivity and migration state | 200 healthy; 503 otherwise, with the same body |
| GET | `/metrics/definitions` | Metric catalogue; optional `?category=` (`profitability`, `liquidity`, `leverage`, `growth`, `cash_flow`) | 200, 422 |
| GET | `/metrics/definitions/{metric_id}` | One definition | 200, 404, 422 |
| GET | `/data-sources` | Registered sources with their configuration and current status | 200, 503 |
| GET | `/pipeline/runs` | Ingestion run history, newest first. Filters: `data_source` (code), `status`; paginated | 200, 404 (unknown `data_source`), 422, 503 |
| GET | `/pipeline/runs/{run_id}` | One run with its validation results | 200, 404, 422, 503 |

All paths are relative to `/api/v1`. The planned `/meta` endpoint was folded into `/health`, which already returns the version, `methodology_version` and environment. `/data-sources/status` was folded into `/data-sources`: each source carries its own `status` object.

### 2.1 Health

`GET /health` reports whether the API process is up. Its `configuration` object lists settings that are missing or invalid by **name only**, never their values. A missing `DATABASE_URL` is an `error`; a missing or placeholder `SEC_USER_AGENT` is a `warning`, because nothing uses it until Phase 2. A Compose stack with no `.env` returns:

```json
{
  "status": "ok",
  "service": "finsight-api",
  "version": "0.1.0",
  "methodology_version": "0.1",
  "environment": "development",
  "build_sha": null,
  "checked_at": "2026-12-09T20:43:29.120000Z",
  "configuration": {
    "status": "incomplete",
    "issues": [{ "setting": "SEC_USER_AGENT", "severity": "warning",
                 "message": "Not set. Provide an application name and a contact email you control.",
                 "required_for": "SEC EDGAR ingestion (Phase 2)" }]
  },
  "scope_note": "..."
}
```

`GET /health/database` distinguishes these states:

| `status` | HTTP | Meaning |
|---|---|---|
| `healthy` | 200 | Connected, and the schema is at the latest Alembic revision |
| `not_configured` | 503 | `DATABASE_URL` is not set |
| `unavailable` | 503 | Connection failed. `database.error` holds the exception class name only. |
| `migrations_pending` | 503 | Connected, but the schema is behind the latest revision (or unmigrated) |
| `schema_mismatch` | 503 | The database is at a revision this code does not know (e.g. newer code was rolled back) |

The body always has `database: { configured, reachable, latency_ms, server_version, error }` and `migrations: { current_revision, head_revision, up_to_date }`, so clients can show *why* the database is not ready, not only that it isn't.

### 2.2 Metric definitions

Definitions only: no values are computed in Phase 1. Each item has `id`, `display_name`, `category`, `description`, `formula`, `unit` (`ratio` or `currency`) with `unit_description`, `required_inputs[]` (`line_item`, `display_name`, `basis` ∈ `period`·`period_end`·`average_balance`·`prior_period`, `optional`), `calculation_notes[]`, `limitations[]`, and `methodology_reference` (a path into [FINANCIAL_METHODOLOGY.md](FINANCIAL_METHODOLOGY.md)). The list response adds `methodology_version`, `count` and a `note` saying no values are computed yet.

The ten Phase 1 metrics: `revenue_growth`, `gross_margin`, `operating_margin`, `net_profit_margin`, `current_ratio`, `quick_ratio`, `debt_to_equity`, `return_on_assets`, `return_on_equity`, `free_cash_flow`.

The `MetricResult` contract that calculators will return from Phase 3 already exists in `backend/app/analytics/results.py` (see 2.4).

### 2.3 Data sources and pipeline

`GET /data-sources` returns rows from the `data_sources` table. The migration registers one: `sec_edgar`, with `enabled: false`. Each item has `status`, which the API computes and never stores:

| Field | Values | Meaning |
|---|---|---|
| `ingestion` | `not_implemented` · `disabled` · `ready` | Whether ingestion code exists for this source and the source is enabled. In Phase 1 every source is `not_implemented`. |
| `configuration` | `complete` · `incomplete` | Whether the settings this source needs are present and valid. `configuration_messages[]` says what is missing. |
| `data_available` | boolean | `true` only after at least one `succeeded` run |
| `last_run`, `last_successful_run_at` | object / timestamp, or `null` | From `ingestion_runs` |

`configuration` is reference metadata: endpoints, documentation and policy URLs, the provider's rate limit, licence summary, attribution and `redistribution_allowed`. Keys that look like credentials (containing `secret`, `password`, `token`, `api_key`, `credential` or `private_key`, at any depth) are rejected by the model; secrets belong in the environment only.

`GET /pipeline/runs` returns `{ items, page, page_size, total }`. In Phase 1 nothing writes runs, so on a fresh database the response is `total: 0` with empty `items`. The API has no endpoint that creates runs, and none is seeded. `GET /pipeline/runs/{id}` adds `validation_results[]` (`validation_type`, `status` ∈ `passed`·`warning`·`failed`, `affected_records`, `message`, `details`).

### 2.4 Shared value objects (Phase 3 onward)


**`FinancialValue`**: every statement cell.
```json
{
  "line_item": "revenue",
  "value": 123456789,
  "unit": "USD",
  "currency": "USD",
  "period": { "type": "FY", "fiscal_year": 2024, "fiscal_quarter": null,
              "start": "2023-10-01", "end": "2024-09-30" },
  "status": "reported",
  "derivation": "direct",
  "is_restated": false,
  "source": { "data_source": "sec_edgar", "accession_number": "0000000000-24-000000",
              "form": "10-K", "filed": "2024-11-15", "concept": "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax" }
}
```
*(Shape illustration only: every value above is a placeholder, not data for any company.)*

**`MetricResult`**
```json
{
  "metric": "return_on_equity",
  "value": null,
  "status": "not_meaningful",
  "reason": "average_equity_non_positive",
  "period": { "type": "FY", "fiscal_year": 2024, "end": "2024-09-30" },
  "inputs": [ { "line_item": "net_income", "value": "…", "status": "reported" },
              { "line_item": "total_equity", "value": "…", "status": "reported", "basis": "average" } ],
  "methodology_version": "0.1"
}
```
`status` ∈ `ok` · `unavailable` · `not_meaningful` · `not_applicable` (see [FINANCIAL_METHODOLOGY.md §1](FINANCIAL_METHODOLOGY.md#1-general-rules)).

**`Freshness`**: attached to any response built from ingested data.
```json
{ "data_source": "sec_edgar", "retrieved_at": "2026-12-08T06:00:12Z", "latest_period_end": "2025-09-27", "is_stale": false }
```

## 3. Phase 2 additions (data pipeline)

`/data-sources` and `/pipeline/runs` already exist (section 2). Phase 2 fills them with real runs and validation results and adds per-source freshness and open validation issues by severity to each source's `status`.

Ingestion is triggered by the CLI (`finsight ingest sec --cik …`), not over HTTP, in Phases 2–3. An authenticated admin endpoint may come later.

## 4. Phase 3 endpoints (company analytics)

| Method | Path | Query | Purpose |
|---|---|---|---|
| GET | `/companies` | `q` (name, ticker or CIK; min 1 char), `sic`, `page`, `page_size` | Search |
| GET | `/companies/{cik}` | — | Profile: name, tickers, SIC, fiscal year end, taxonomy, latest filings, freshness |
| GET | `/companies/{cik}/filings` | `form`, `page` | Filing index |
| GET | `/companies/{cik}/statements/{statement}` | `statement` ∈ `income`·`balance`·`cash_flow`; `period` ∈ `annual`·`quarterly`·`ttm`; `from_fy`, `to_fy` | `{ "line_items": [...definitions], "periods": [...], "values": FinancialValue[][] }`. Cells with no data are present, with `status: "unavailable"`. |
| GET | `/companies/{cik}/metrics` | `metrics` (comma list or `all`), `period`, `from_fy`, `to_fy` | `MetricResult[]` per period |
| GET | `/companies/{cik}/values/{line_item}/lineage` | `period_end`, `period_type` | Raw facts and filings behind one value, including restatement history |
| GET | `/comparisons` | `ciks` (2–6), `metrics`, `period`, `fiscal_year` | Side-by-side `MetricResult`s with per-company period ends and an `alignment_warnings[]` list |

## 5. Later phases (shapes to be finalized in their phase)

| Phase | Method | Path |
|---|---|---|
| 4 | GET | `/securities/{ticker}/prices?from=&to=&adjusted=true` |
| 4 | GET/POST | `/portfolios` |
| 4 | GET/PATCH/DELETE | `/portfolios/{id}` |
| 4 | GET/POST | `/portfolios/{id}/transactions` |
| 4 | POST | `/portfolios/{id}/transactions/{txn_id}/void` |
| 4 | GET | `/portfolios/{id}/positions?as_of=` |
| 4 | GET | `/portfolios/{id}/performance?from=&to=&benchmark=SPY` (TWR, XIRR, benchmark TWR, daily series) |
| 5 | GET | `/risk/securities/{ticker}?window=252&benchmark=SPY` |
| 5 | GET | `/risk/portfolios/{id}?window=252` |
| 5 | GET | `/risk/correlation?tickers=A,B,C&window=252` |
| 6 | POST | `/forecasts/runs` (target, entity, model, horizon, `as_of`, scenario assumptions) |
| 6 | GET | `/forecasts/runs/{id}` (points, intervals, evaluation vs baseline) |
| 6 | GET | `/forecasts/accuracy?target=&model=` |
| 7 | POST | `/reports` (type, params, format `csv`·`xlsx`·`pdf`) → 202 with report id |
| 7 | GET | `/reports/{id}`, `/reports/{id}/download` |

Portfolio endpoints require authentication before any shared deployment (see [ARCHITECTURE.md §8](ARCHITECTURE.md#8-security-baseline)).
