# API Contracts — v1

Status: **implemented through Phase 7.** Sections 2–8 describe the endpoints each phase added, with deviations from the Phase 0 plan.

The authoritative contract is the OpenAPI document the API serves at `/api/v1/openapi.json` (interactive docs at `/api/v1/docs`). A copy is committed as `frontend/lib/api/openapi.json`, and the frontend's TypeScript types (`frontend/lib/api/schema.d.ts`) are generated from it. CI regenerates both and fails if they differ from the committed files, so the client cannot silently drift from the API.

## 1. Conventions

| Topic | Rule | Status |
|---|---|---|
| Base path | `/api/v1`. The frontend's `NEXT_PUBLIC_API_BASE_URL` is the API **origin** (e.g. `http://localhost:8000`); the generated paths already include `/api/v1`. Empty means the page's own origin, as in the production deployment (§9). | Implemented |
| Methods | Phase 1 is read-only: `GET` only. CORS allows `GET` from the `CORS_ORIGINS` allow-list. | Implemented |
| Identifiers | Path and query identifiers use strict patterns (e.g. `^[a-z0-9_]{1,64}$` for metric ids). Companies will be identified by **CIK** (10-digit, zero-padded; unpadded input accepted and padded) and securities by ticker resolved to an internal record. | Patterns implemented; CIK from Phase 3 |
| Dates | ISO 8601; timestamps in UTC with offset (`2026-12-09T20:43:29.237037Z`) | Implemented |
| Numbers | JSON numbers, unrounded. Ratios are fractions (`0.253`), never pre-multiplied percentages. | Applies from Phase 3 |
| Pagination | `?page=1&page_size=50` (page ≥ 1; `page_size` 1–200, default 50). Response: `{ "items": [...], "page": 1, "page_size": 50, "total": 0 }` | Implemented (`/pipeline/runs`) |
| Errors | `application/problem+json` (RFC 9457), see 1.1 | Implemented |
| Request IDs | Every response carries `X-Request-ID`. A client-supplied `X-Request-ID` matching `^[A-Za-z0-9._-]{1,64}$` is reused; anything else is replaced. The same id appears in problem bodies and in the API's JSON logs. | Implemented |
| Caching | Every successful JSON `GET` carries an `ETag` (hash of the body) and `Cache-Control: no-cache`; `If-None-Match` with a matching tag answers `304` without a body. Errors and health checks are `no-store` (§9) | Implemented (Phase 8) |
| Rate limits | Shared deployments only: `429 rate-limited` with `Retry-After` per client, on every request except health checks, and separately on report creation (§9) | Implemented (Phase 8) |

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
| `local-only-feature` | 403 | A portfolio, security, price, risk, rate or import endpoint called outside `FINSIGHT_ENV=development`/`test` (Phases 4 and 5, §5 and §6). Demo portfolios are readable everywhere (§9) |
| `conflict` | 409 | A portfolio name already in use (case-insensitive), or a transaction already voided |
| `ledger-conflict` | 422 | A transaction (or a void) that would make the ledger impossible to replay, e.g. selling more than is held |
| `price-file-rejected` | 422 | A malformed price CSV. The body adds `problems: ["line 4: close is not a number", …]`, every problem in the file |
| `rate-file-rejected` | 422 | A malformed rate CSV, with the same `problems` list (Phase 5) |
| `rate-limited` | 429 | A shared deployment's request or report-creation limit was reached. `Retry-After` gives the seconds to wait (Phase 8) |
| `content-too-large` | 413 | A request body over 64 KiB on a shared deployment, or 8 MiB locally (Phase 8) |

Request bodies that fail validation answer `validation-error` with `loc` starting at `body`.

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

Definitions only: this endpoint returns no values (values for an ingested company are at the Phase 3 endpoints in section 4). Each item has `id`, `display_name`, `category`, `description`, `formula`, `unit` (`ratio` or `currency`) with `unit_description`, `display_format` (`percent`·`multiple`·`currency`, how the UI shows the value), `required_inputs[]` (`line_item`, `display_name`, `basis` ∈ `period`·`period_end`·`average_balance`·`prior_period`, `optional`), `calculation_notes[]`, `limitations[]`, and `methodology_reference` (a path into [FINANCIAL_METHODOLOGY.md](FINANCIAL_METHODOLOGY.md)). The list response adds `methodology_version`, `count` and a `note` saying where values are served.

The seventeen metrics (methodology 0.2): `revenue_growth`, `gross_margin`, `operating_margin`, `net_profit_margin`, `current_ratio`, `quick_ratio`, `debt_to_equity`, `debt_ratio`, `return_on_assets`, `return_on_equity`, `asset_turnover`, `inventory_turnover`, `operating_income_growth`, `net_income_growth`, `free_cash_flow`, `operating_cash_flow_margin`, `free_cash_flow_margin`. Phase 1 defined the first ten.

### 2.3 Data sources and pipeline

`GET /data-sources` returns rows from the `data_sources` table. The migrations register one: `sec_edgar` (enabled since Phase 2). Each item has `status`, which the API computes on every request and never stores:

| Field | Values | Meaning |
|---|---|---|
| `ingestion` | `not_implemented` · `disabled` · `ready` | Whether ingestion code exists for this source and the source is enabled. Since Phase 2, `sec_edgar` is `ready`. The web app shows **Ingestion needs configuration** while `configuration` is `incomplete`. |
| `configuration` | `complete` · `incomplete` | Whether the settings this source needs are present and valid. `configuration_messages[]` says what is missing. |
| `data_available` | boolean | `true` once a run has succeeded or stored records (raw facts) exist |
| `retrieval_health`, `retrieval_health_reason` | `unknown` · `ok` · `degraded` · `failing`, text | From the latest **completed** run only: `succeeded` → `ok`, `partial` → `degraded`, `failed` → `failing`, none → `unknown` |
| `last_attempted_retrieval_at` | timestamp or `null` | Start of the latest run that made SEC requests |
| `last_successful_retrieval_at` | timestamp or `null` | Latest time an SEC document was stored |
| `record_counts` | `{companies, filings, raw_facts, normalized_facts, ticker_map_entries}` or `null` | Stored rows. SEC only; `null` for sources without tables |
| `open_validation_issues` | `{failed, warning, companies_affected}` or `null` | Non-passing results from each company's latest run |
| `freshness` | `{latest_period_end, oldest_facts_retrieved_at, newest_facts_retrieved_at, stale_companies, companies_without_facts, max_age_days}` or `null` | `stale_companies` counts facts older than `SEC_FACTS_MAX_AGE_DAYS`; companies with no facts at all are counted separately |
| `recent_errors` | `[{run_id, status, completed_at, error_summary}]` | Up to five recent runs with an error summary |
| `last_run`, `last_successful_run_at` | object / timestamp, or `null` | From `ingestion_runs` |

`configuration` is reference metadata: endpoints, documentation and policy URLs, the provider's rate limit, licence summary, attribution and `redistribution_allowed`. Keys that look like credentials (containing `secret`, `password`, `token`, `api_key`, `credential` or `private_key`, at any depth) are rejected by the model; secrets belong in the environment only.

`GET /pipeline/runs` returns `{ items, page, page_size, total }`. Only ingestion jobs (the SEC CLI) write runs; on a fresh database the response is `total: 0` with empty `items`. The API has no endpoint that creates runs, and none is seeded. Since Phase 2 each run also has `run_type`, `duration_seconds` (null while running) and the counters `companies_processed`, `companies_failed`, `filings_processed`, `raw_facts_retrieved`, `raw_facts_inserted`, `normalized_facts_created`, `records_skipped`, `validation_warnings`, `validation_failures` and `api_requests` (see [DATA_DICTIONARY.md](DATA_DICTIONARY.md#ingestion_runs--implemented-phase-1-written-by-the-sec-pipeline-since-phase-2)). `GET /pipeline/runs/{id}` adds `validation_results[]` (`validation_type`, `status` ∈ `passed`·`warning`·`failed`, `affected_records`, `message`, `details`, and since Phase 2 `cik` and `subject_type`).

### 2.4 Shared value objects (implemented in Phase 3)

**`StatementCell`**: every statement value. A cell with no data is still present, with a status, and its value is `null`; it is never zero.
```json
{
  "status": "ok",
  "value": 123456789,
  "period_start": "2023-10-01",
  "period_end": "2024-09-28",
  "derivation": "reported",
  "fact_ids": [101],
  "is_restated": false,
  "has_warning": false
}
```
`status` ∈ `ok` · `unavailable` (nothing reported) · `invalid` (conflicting values in one filing) · `other_currency` (reported only in a currency other than the reporting currency) · `not_additive` (per-share values have no TTM sum). `derivation` is `reported`, a derivation code, or `ttm_sum_of_four_quarters` (four `fact_ids`). Each fact id resolves to its SEC sources at `/companies/{cik}/facts/{fact_id}/source`.

**`MetricResult`** (`backend/app/analytics/results.py`; API model `MetricResultOut`)
```json
{
  "metric_id": "return_on_equity",
  "fiscal_year": 2024,
  "fiscal_period": "FY",
  "status": "not_meaningful",
  "value": null,
  "value_exact": null,
  "reason": "non_positive_average_equity",
  "inputs": [
    { "line_item": "net_income", "role": "period", "status": "used",
      "fiscal_year": 2024, "fiscal_period": "FY", "period_end": "2024-09-28", "value": 123, "fact_ids": [7] },
    { "line_item": "stockholders_equity", "role": "opening_balance", "status": "used",
      "fiscal_year": 2023, "fiscal_period": "FY", "period_end": "2023-09-30", "value": -456, "fact_ids": [9] }
  ]
}
```
*(Shape illustrations only: every value above is a placeholder, not data for any company.)*

`status` ∈ `ok` · `unavailable` · `not_meaningful` · `not_applicable` (see [FINANCIAL_METHODOLOGY.md §1](FINANCIAL_METHODOLOGY.md#1-general-rules)). `value` is a JSON number; `value_exact` is the unrounded decimal as a string. Input `role` ∈ `period` · `period_end` · `opening_balance` · `prior_period`; input `status` ∈ `used` · `missing` · `invalid` · `other_currency` · `not_reported` (an optional input) · `not_additive`. Reasons are `missing_input:<line item>`, `invalid_input:<line item>`, `not_additive:<line item>`, `currency_mismatch`, `zero_denominator`, `non_positive_revenue`, `non_positive_assets`, `non_positive_average_assets`, `non_positive_equity`, `non_positive_average_equity`, `non_positive_average_inventory`, `non_positive_prior_period`, `cost_of_revenue_not_reported`, `unclassified_balance_sheet` and `inventory_not_reported`.

**`Freshness`**: attached to any response built from ingested data.
```json
{ "data_source": "sec_edgar", "retrieved_at": "2026-12-08T06:00:12Z", "latest_period_end": "2025-09-27", "is_stale": false }
```

## 3. Phase 2 endpoints (implemented)

All read-only. They serve only what ingestion runs have stored; with no ingested company the lists are empty. Path parameter `cik` accepts 1–10 digits with an optional `CIK` prefix and is zero-padded (`320193` → `0000320193`). Other input gives `422`, and an unregistered CIK gives `404`, both as problem documents. Page sizes are capped at 200.

| Method | Path | Query | Returns |
|---|---|---|---|
| GET | `/companies` | `q` (name, current or former ticker or name, or CIK; 1–100 chars), `sort` ∈ `name`·`cik`·`latest_filing_date`·`last_ingested`, `page`, `page_size` (default 50) | `CompanyPage`: `{page, page_size, total, items: CompanySummary[]}` with tickers, SIC, fiscal year end, filing and normalized-fact counts, latest filing and period end, last ingestion status |
| GET | `/companies/{cik}` | — | `CompanyProfile`: summary plus entity type, state of incorporation, taxonomies, identifier history, latest filings, per-statement availability (`metrics_available`, `metrics_missing`, observation count, latest period end), `freshness` and the EDGAR company URL |
| GET | `/companies/{cik}/filings` | `form`, `filed_from`, `filed_to`, `report_from`, `report_to`, `page`, `page_size` | `FilingPage`, newest first. Each filing has its archive URL, amendment flag, `record_source` and the number of raw facts it supplied |
| GET | `/companies/{cik}/facts` | `metric`, `statement`, `fiscal_year`, `fiscal_period`, `frequency`, `filed_from`, `filed_to`, `period_end_from`, `period_end_to`, `page`, `page_size` (default 100) | `FactPage` of `NormalizedFactOut`, current normalization version only. `value` is unrounded, and null only when `validation_status` is `invalid`. Each fact carries derivation, concept, restatement flags, validation messages and its source filing |
| GET | `/companies/{cik}/facts/{fact_id}/source` | — | `FactLineage`: the normalized fact, the selection policy, derivation details, the first reported value, and `lineage[]` of `{role, raw_fact, filing}`. Each raw fact is exactly as published, with its source document (URL, SHA-256, retrieval times). Also returns earlier normalization versions and the attribution. `404` if the fact belongs to another company |
| GET | `/companies/{cik}/data-quality` | — | `DataQualityReport`: raw (mapped and unmapped), normalized and valid/warning/invalid counts, `completeness`, per-metric availability, `missing_metrics`, unmapped and excluded concepts with reasons, validation results of the latest run, freshness and explanatory notes |
| GET | `/reference/sec-mappings` | — | `MappingRegistry`: mapping and normalization versions, metric definitions, and every concept mapping with priority, status and accounting meaning. Needs no database |

`Freshness` (on profiles and data-quality reports):
```json
{ "data_source": "sec_edgar", "metadata_retrieved_at": "…", "facts_retrieved_at": "…",
  "latest_filing_date": "…", "latest_period_end": "…", "is_stale": false }
```
`is_stale` is true only when facts were retrieved more than `SEC_FACTS_MAX_AGE_DAYS` ago. A company with no facts has `facts_retrieved_at: null` and `is_stale: false`.

Ingestion is triggered by the CLI (`python -m app.cli sec …`, see [SEC_INGESTION.md §3](SEC_INGESTION.md#3-command-line-interface)), not over HTTP. An authenticated admin endpoint may come later.

## 4. Phase 3 endpoints (company analytics, implemented)

Built on `normalized_facts`; nothing is computed from data that was not ingested. `view` ∈ `annual` · `quarterly` · `ttm` (default `annual`; rules in [FINANCIAL_METHODOLOGY.md §3](FINANCIAL_METHODOLOGY.md#3-company-metrics)). Invalid parameters answer 422 with a `validation-error` problem; an unknown company answers 404.

| Method | Path | Query | Response |
|---|---|---|---|
| GET | `/companies/{cik}/statements/{statement}` | `statement` ∈ `income_statement` · `balance_sheet` · `cash_flow_statement`; `view`; `from_fy`, `to_fy` | `StatementTable`: `currency` (reporting currency), `periods[]` (`fiscal_year`, `fiscal_period`, `label`, `period_end`), `rows[]` (`line_item` definition + one `StatementCell` per period, every line item present even without data), `notes[]` |
| GET | `/companies/{cik}/metrics` | `metrics` (comma list of ids, or `all`), `view`, `from_fy`, `to_fy` | `CompanyMetrics`: `currency`, `methodology_version`, `periods[]`, `metrics[]` (`metric_id`, `display_name`, `category`, `unit`, `display_format`, `formula`, one `MetricResult` per period) |
| GET | `/comparisons` | `ciks` (2–6, comma separated, no duplicates), `view`, `metrics`, `fiscal_year` and `fiscal_period` (`FY` for annual, `Q1`–`Q4` otherwise; both or neither outside the annual view; default: the latest common period) | `Comparison`: `fiscal_year`, `fiscal_period`, `companies[]` (`name`, `fiscal_year_end`, `currency`, the compared `period` or `null`), `metrics[]` (one `MetricResult` per company, in request order), `alignment_warnings[]` (`code`, `message`, `ciks`) |

Deviations from the Phase 0 plan: statement keys are the normalized statement names (`income_statement`, not `income`); the period selector is named `view` (it is not a single period); comparisons take `fiscal_period` alongside `fiscal_year`; values carry `value_exact`; and a statement cell links fact ids instead of embedding one source, because TTM values have four.

## 5. Phase 4 endpoints (market data and portfolios, implemented)

**Local only.** Every endpoint in this section answers `403 local-only-feature` unless the API runs with `FINSIGHT_ENV=development` or `test`. There are no accounts yet, so portfolios belong to one implicit owner ([ARCHITECTURE.md §13.2](ARCHITECTURE.md#132-single-owner-local-only)). Money and quantities are exact decimal strings (never scientific notation). Ratios and returns are fractions (`"0.0495000000"` = 4.95%).

| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/securities` | — | `SecurityList`: each security's symbol, name, exchange, currency, type, `coverage[]` per source (`source` with `user_provided`, attribution and adjustment basis; count, first and last date, latest close, warning rows), and `valuation_source` |
| GET | `/securities/{symbol}/prices` | `source` (code; default the valuation source), `start`, `end` | `PriceHistory`: OHLC, `adj_close`, volume and `validation_status` per day from one source. `404` for an unknown symbol or a source without prices |
| POST | `/prices/imports` | `PriceImportRequest`: `symbol`, `currency` (required, never guessed), `csv` (≤ 5 MiB), optional `name`, `exchange`, `security_type`, `file_name` | `201 PriceImportResult`: run id and status, row counts (received, stored, inserted, updated, unchanged, excluded), date range, `findings[]`. A malformed file → `422 price-file-rejected` with every problem |
| GET | `/portfolios` | — | `PortfolioList`: `items[]` plus `owner_note` (the single-owner limitation) and `read_only`. On a shared deployment, only demo portfolios (§9) |
| POST | `/portfolios` | `PortfolioIn`: `name` (1–100), `description`, `cost_basis_method` ∈ `fifo`·`average_cost`, `benchmark_symbol` | `201 PortfolioOut` (with `transaction_count`, `first_trade_date`, `benchmark_symbol`). Duplicate name → `409` |
| GET · PATCH · DELETE | `/portfolios/{id}` | PATCH: any of the `PortfolioIn` fields; `benchmark_symbol: null` removes the benchmark | `PortfolioOut`; DELETE → `204` (the transactions go too; stored prices stay) |
| GET | `/portfolios/{id}/transactions` | `include_voided` (default `true`) | `TransactionList` in (trade date, id) order, each with its signed `cash_effect` |
| POST | `/portfolios/{id}/transactions` | `TransactionIn`: `txn_type`, `trade_date`, and the fields that type takes ([FINANCIAL_METHODOLOGY.md §4](FINANCIAL_METHODOLOGY.md#4-portfolio-accounting)); a field the type does not take is a `422`, as is a future date | `201 TransactionOut`, or `422 ledger-conflict` if the ledger could not be replayed with it |
| POST | `/portfolios/{id}/transactions/{txn_id}/void` | `{reason}` (1–500) | `TransactionOut` with `voided_at` and `void_reason`. `409` if already voided, `422 ledger-conflict` if removing it breaks a later transaction |
| GET | `/portfolios/{id}/holdings` | `as_of` (default today) | `Holdings`: `holdings[]` (quantity, average cost, basis, price, price date, `price_source`, `price_stale`, market value, unrealized P&L and return, weight, realized P&L, dividends), `closed_positions[]`, `totals`, `warnings[]` (`unpriced_position`, `stale_price`, `user_provided_prices`, `negative_cash`, `currency_mismatch`, `price_warnings`) |
| GET | `/portfolios/{id}/performance` | `end` (default: the latest day every held security has a price) | `Performance`: `status` `available` or `unavailable` with `reason` and `detail`; `start`, `end`, `twr`, `twr_annualized` (≥ 1 year only), `xirr` or `xirr_note` (≥ 30 days only), `end_value`, `net_external_flows`, `benchmark` (`symbol`, `basis`, `total_return`, `source`, `note`) or `benchmark_reason`, `stale_price_days`, daily `points[]`, `price_sources[]`, `methodology` |

Deviations from the Phase 0 plan: `positions` is named `holdings`; prices are addressed by `symbol` with an explicit `source` instead of `adjusted=true` (both `close` and `adj_close` are returned); the benchmark is a portfolio setting, not a query parameter; performance takes only `end` (the start is the first transaction); and a price import endpoint was added for the CSV source. Tiingo refreshes run from the CLI only.

## 6. Phase 5 endpoints (risk analytics and reference rates, implemented)

**Local only**, like §5: `403 local-only-feature` unless `FINSIGHT_ENV` is `development` or `test`. Risk values are fractions rounded to 10 decimal places (`"0.1800000000"` = 18%); Sharpe and beta are plain ratios. Every measure is a `RiskMeasure`: `status` `available` or `unavailable`, `value` (null when unavailable), `observations`, and, when unavailable, `reason` (`insufficient_data`, `no_risk_free_rate`, `no_benchmark_prices`, `currency_mismatch`, `zero_variance`, or the portfolio's own performance reason) and `detail`. Every risk response carries `window` (`requested_observations`, `observations`, `start`, `end`, `frequency: daily`), `warnings[]` (`code`, `message`), `methodology`, and `statement: "Historical measures; not a forecast."` Formulas: [FINANCIAL_METHODOLOGY.md §5](FINANCIAL_METHODOLOGY.md#5-risk-analytics).

| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/risk/securities/{symbol}` | `window` (daily returns, 60–2,520, default 252), `benchmark` (default `SPY`), `end` | `SecurityRisk`: `symbol`, `currency`, `price_basis`, `price_source`, `benchmark` (`symbol`, `basis`, `source`, or `reason`), `risk_free` (`series`, `source` with `user_provided`, `mean_annual_percent`, `conversion`), `measures` (`volatility`, `max_drawdown` with peak, trough and recovery dates, `sharpe`, `beta`, `correlation`, `downside` with worst day, worst 21 days and 5% quantile). `404` for an unknown symbol or one without prices |
| GET | `/risk/portfolios/{id}` | `window`, `end` | `PortfolioRisk`: the same `measures` on the portfolio's time-weighted returns, its benchmark (or `null`), `concentration` (`hhi`, `effective_n`, `top_1`, `top_1_name`, `top_5`), `sector_concentration` (`concentration`, `divisions[]`, `unclassified_weight`, `classification`), `holdings[]` (market value, weight, SIC code and division), `price_sources[]` |
| GET | `/risk/correlation` | `symbols` (2–10, comma separated; duplicates dropped), `window`, `end` | `CorrelationMatrix`: `symbols`, `cells[]` (each unordered pair once: `a`, `b`, `status`, `value`, `observations`, `reason`), `price_sources[]` |
| GET | `/reference-rates` | — | `RateSeriesList`: `risk_free_series` (`DTB3`) and `items[]` per series and source (`source` with `user_provided`, observation count, first and last date, `latest_value_percent`, warning rows, `used_for_risk`) |
| POST | `/reference-rates/imports` | `RateImportRequest`: `series` (default `DTB3`), `csv` (≤ 5 MiB), optional `file_name` | `201 RateImportResult`: run id and status, row counts (received, missing, stored, inserted, updated, unchanged, excluded), date range, `findings[]`. A malformed file → `422 rate-file-rejected` with every problem |

Deviations from the Phase 0 plan: securities are addressed by `symbol` and the correlation list is `symbols` (as in §5); the window counts daily returns, not calendar days; and a rate import endpoint was added for the CSV source. FRED refreshes run from the CLI only.

## 7. Phase 6 endpoints (forecasting, implemented)

**Local only**, like §5. Every run carries `statement: "Estimate, not a reported figure, a guarantee or investment advice."`, the model, training window, as-of date, verdict, evaluation and `limitations[]`. Values are JSON numbers: USD for fundamentals, log returns for returns. Rules: [FINANCIAL_METHODOLOGY.md §6](FINANCIAL_METHODOLOGY.md#6-forecasting).

| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/forecasts/models` | — | `ForecastCatalog`: per target (`revenue`, `net_income`, `log_return`) the subject kind, unit, frequency, allowed `horizons`, `default_horizon`, whether scenarios apply, `models[]` and `baselines[]` (name, description, minimum observations) |
| POST | `/forecasts/runs` | `ForecastRunCreate`: `target`, `cik` (fundamentals) or `symbol` (returns), `model`, `horizon`, `as_of` (default today, never in the future), `bull_growth_pp` and `bear_growth_pp` (−50 to 50, defaults +5 and −5, bear ≤ bull) | `201 ForecastRunDetail` (below). `404` for an unknown company or security or one without prices; `422` for an unknown model, a horizon outside the catalog, no filings by `as_of`, or too little history (the message gives what is needed and what is available). Nothing is stored on failure |
| GET | `/forecasts/runs` | `target`, `cik`, `symbol` (all optional) | `ForecastRunList`: `items[]` of `ForecastRunSummary` (id, target, `subject`, model, horizon and `horizon_unit`, `as_of`, training window, `verdict`, `created_at`), newest first, at most 500 |
| GET | `/forecasts/runs/{id}` | — | `ForecastRunDetail`: the summary plus `model_version`, `model_description`, `unit`, `frequency`, `observations`, `params`, `assumptions`, `inputs` (`history[]`, `vintages`, `restated_periods`, price basis and source), `series[]` (each series and scenario with `points[]`: step, `target_label`, `target_period_end`, `point`, `lower`, `upper`), `evaluations[]`, `verdict_detail` (`status`, `detail`, `not_beaten[]`), `backtest[]`, `sensitivity[]` (fundamentals) or null, `realized[]` (steps whose actual is now known: point, actual, error), `limitations[]`, `methodology` |
| DELETE | `/forecasts/runs/{id}` | — | `204` |
| GET | `/forecasts/accuracy` | `target` | `ForecastAccuracy`: per target and series, the runs, realized steps, realized MAE and bias against current data |

Deviations from the Phase 0 plan: the entity is a `cik` or a `symbol`; `/forecasts/accuracy` groups by series and filters by target only; a model catalog, a run list and delete were added.

## 8. Phase 7 endpoints (reports, implemented)

Company and comparison reports are served everywhere. Portfolio, risk and forecast reports, and the report history, are **local only**, like §5. Reports, formats and export gating: [REPORTS.md](REPORTS.md).

| Method | Path | Body / query | Response |
|---|---|---|---|
| GET | `/reports/types` | — | `ReportCatalog`: `types[]` (`type`, `label`, `description`, `formats`, `local_only`) and `export_policy` (the gating rule in words) |
| POST | `/reports` | `ReportCreate`: `format` (`csv`, `xlsx`, `pdf`) and `params`, chosen by `params.type`: `company_summary` (`cik`, `view`, `periods` 1–20, default 5); `comparison` (`ciks` 2–6, `view`, optional `fiscal_year` and `fiscal_period`); `portfolio` (`portfolio_id`, optional `as_of`); `security_risk` (`symbol`, `window` 60–2,520, default 252, `benchmark` default `SPY`, optional `end`); `portfolio_risk` (`portfolio_id`, `window`, optional `end`); `forecast` (`run_id`) | `201 ReportOut`: `id`, `report_type`, `title`, `subject`, `file_format`, `media_type`, `file_name`, `size_bytes`, `sha256`, `params`, `data_as_of`, `methodology_version`, `generator_version`, `local_only`, `notices[]` (e.g. withheld values), `created_at`, `download_path`. `404` for an unknown company, portfolio, security or run; `422` for invalid parameters, a subject without data, or a file over 10 MiB; `403 local-only-feature` for a local-only type outside development and test. Generation is synchronous |
| GET | `/reports` | — | `ReportList`: `items[]` of `ReportOut`, newest first, at most 500. Local only |
| GET | `/reports/{id}` | — | `ReportOut`. A local-only report is `403` outside development and test |
| GET | `/reports/{id}/download` | — | The stored bytes with the report's media type, `Content-Disposition: attachment`, `X-Content-SHA256`, a strong `ETag`, `Cache-Control: private, no-cache` and `nosniff`. Same access rule as `GET /reports/{id}` |
| DELETE | `/reports/{id}` | — | `204`. Local only |

Deviations from the Phase 0 plan: `POST /reports` returns `201` with the finished report instead of `202` with a job id, because generation takes well under a second and the owner chose synchronous generation without a job queue; `params.type` carries the type; a catalog, a list and delete were added.

In a shared deployment, CORS still allows only `GET` from the browser, so company and comparison reports are created there with a direct request, or by serving the web app from the API's origin ([REPORTS.md §8](REPORTS.md#8-known-limitations)).

Serving private portfolios on a shared deployment needs accounts first ([ARCHITECTURE.md §8](ARCHITECTURE.md#8-security-baseline)); Phase 8 serves only demo portfolios there (§9).

## 9. Phase 8 changes (shared deployments, implemented)

No endpoint was added. These rules apply when the API runs with `FINSIGHT_ENV=production`, as in [DEPLOYMENT.md](DEPLOYMENT.md). Locally (`development`, `test`) nothing changes except ETags.

**Demo portfolios are public and read-only.** A portfolio with `is_demo: true` can be read by anyone. That covers `GET /portfolios/{id}`, `/transactions`, `/holdings`, `/performance`, `GET /risk/portfolios/{id}`, and reports of type `portfolio` and `portfolio_risk` on it. Every other portfolio id, known or not, answers `403 local-only-feature`, so ids cannot be probed. Creating, changing, voiding and deleting are refused for every portfolio. `GET /portfolios` lists only demo portfolios. `PortfolioOut.read_only` and `PortfolioList.read_only` are `true`, and `owner_note` explains the demo. `is_demo` cannot be set through the API. Every operation's classification is checked in `backend/tests/api/test_public_access.py`.

**Prices that may not be redistributed are withheld.** Public holdings leave out `price` for a source whose licence forbids redistribution (Tiingo), and add a `prices_withheld` warning naming the symbols. Market values and returns derived from those prices stay, with their source.

**Reports.** Reports on demo portfolios are public. A stored report records whether it is local only, as in §8. `POST /reports` has its own limit, `REPORT_RATE_LIMIT_PER_HOUR` per client (default 20). Creating a report first deletes stored reports older than `REPORT_RETENTION_DAYS` (default 30; `0` keeps them).

**Limits.**

| Rule | Shared deployment | Local |
|---|---|---|
| Requests per client per minute (`RATE_LIMIT_PER_MINUTE`, default 300) | `429 rate-limited` with `Retry-After` and `Cache-Control: no-store`; `/health*` is not counted | Off |
| Request body | 64 KiB, else `413 content-too-large` | 8 MiB (CSV imports) |
| `/api/v1/docs` (Swagger UI) | Not served (`404`); `/api/v1/openapi.json` stays public | Served |
| CORS | `GET` only, from `CORS_ORIGINS`; the production web app is on the same origin and needs none | `GET`, `POST`, `PATCH`, `DELETE` |

**Headers.** Every response carries `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cross-Origin-Resource-Policy: same-site` and, except on the Swagger UI, `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'`. Successful JSON `GET`s carry `ETag` and `Cache-Control: no-cache` and honour `If-None-Match` with `304`. Errors and health checks are `Cache-Control: no-store`. Report downloads keep the strong `ETag` and `private, no-cache` of §8.
