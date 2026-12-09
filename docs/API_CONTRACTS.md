# API Contracts — v1 (initial)

Status: **Proposed (Phase 0)**. The FastAPI-generated OpenAPI document (`/api/v1/openapi.json`) becomes the authoritative contract once implemented. This file defines the first endpoints and the shared conventions they follow.

## 1. Conventions

| Topic | Rule |
|---|---|
| Base path | `/api/v1` |
| Identifiers | Companies by **CIK** (10-digit, zero-padded; the API also accepts unpadded and pads it). Securities by ticker in query parameters, resolved to an internal security record. |
| Dates | ISO 8601 (`2025-09-27`); timestamps in UTC with `Z` |
| Numbers | JSON numbers, unrounded. Ratios are fractions. |
| Pagination | `?page=1&page_size=50` (max 200). Response: `{ "items": [...], "page": 1, "page_size": 50, "total": 1234 }` |
| Errors | `application/problem+json` (RFC 9457): `{ "type": "https://finsight.dev/errors/company-not-found", "title": "...", "status": 404, "detail": "...", "instance": "/api/v1/companies/0000000001", "request_id": "..." }` |
| Validation errors | 422 problem+json with `errors: [{ "loc": [...], "msg": "..." }]` |
| Caching | `ETag` + `Cache-Control: max-age` on fundamentals (they change only on new filings) |
| Rate limits | 429 problem+json with `Retry-After` on expensive endpoints |

### 1.1 Shared value objects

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

## 2. Phase 1 endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness: `{ "status": "ok" }` |
| GET | `/health/ready` | Readiness: DB reachable, migrations at head |
| GET | `/meta` | App version, `methodology_version`, enabled data sources |
| GET | `/metrics/definitions` | Catalogue: code, name, formula (text), unit, category, notes. It is generated from the same registry the calculators use, so docs and code cannot drift. |

## 3. Phase 2 endpoints (data pipeline)

| Method | Path | Purpose |
|---|---|---|
| GET | `/data-sources` | Registered sources with license summary, attribution and `redistribution_allowed` |
| GET | `/data-sources/status` | Per-source freshness, last successful run, open validation issues by severity |
| GET | `/pipeline/runs?source=&status=&page=` | Ingestion run history |
| GET | `/pipeline/runs/{id}` | One run with its validation results |

Ingestion is triggered by the CLI (`finsight ingest sec --cik 320193`), not over HTTP, in Phases 2–3. An authenticated admin endpoint may come later.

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
