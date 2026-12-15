# FinSight Architecture

Status: **Phase 1 implemented.** Sections 1–9 are the target design. [Section 10](#10-what-phase-1-implements) describes what exists in the code today and where it deviates from the target. Anything not listed in section 10 is not built yet.

## 1. Goals that drive the design

1. **Traceability.** Every displayed number can be traced to a source value (e.g. an SEC accession number and XBRL concept), a transformation, and a formula.
2. **Correctness before breadth.** Financial calculations are pure functions with unit tests, not code inside UI components or SQL views that cannot be tested in isolation.
3. **Honest states.** "Unavailable", "not meaningful" and "stale" are first-class API values, not `0` or missing keys.
4. **Small operational footprint.** One API service, one database and one web app. Add infrastructure only when a measured need appears.

## 2. System overview

```text
                ┌─────────────────────────────── backend (Python) ───────────────────────────────┐
 SEC EDGAR ──►  │ ingestion/ ──► raw tables ──► transforms/ ──► normalized tables                │
 market data ─► │  (adapters,     (immutable     (pure, versioned   (financial_value,            │
 FRED ───────►  │   rate limits)   source facts)  mapping rules)     market_price, ...)           │
                │                                     │                                          │
                │                         validation/ ┘ ──► validation_result, ingestion_run     │
                │                                                                                │
                │ analytics/ (pure functions: ratios, returns, risk, forecasting; no I/O)        │
                │        ▲                                                                       │
                │ services/ (load from DB, call analytics, assemble responses with provenance)   │
                │        ▲                                                                       │
                │ api/ (FastAPI routers, Pydantic schemas, OpenAPI)  ◄── CLI (finsight ingest …) │
                └────────┬───────────────────────────────────────────────────────────────────────┘
                         │ JSON over HTTP, contract = OpenAPI → generated TS types
                ┌────────▼──────── frontend (Next.js) ──────────────┐
                │ app/ routes · features/ · components/ · lib/api   │
                └───────────────────────────────────────────────────┘
                PostgreSQL 16 (Alembic migrations)
```

### Layer rules

| Layer | May import | Must not |
|---|---|---|
| `analytics/` | numpy, pandas, stdlib, `core/` types | DB, HTTP, FastAPI, environment variables |
| `ingestion/` | `core/`, `models/`, HTTP client | analytics, API |
| `services/` | `analytics/`, `models/`, `schemas/` | FastAPI request objects |
| `api/` | `services/`, `schemas/` | SQL, calculations |
| frontend | generated API types, `lib/format` | financial calculations (formatting only) |

Rule of thumb: if a number appears in the UI, the backend computed it and the API returned it with its provenance. The frontend only formats it.

## 3. Technology decisions

| Concern | Choice | Notes / deviations from the brief |
|---|---|---|
| API | FastAPI, Pydantic v2 | As briefed |
| ORM / migrations | SQLAlchemy 2.0 (typed, sync), Alembic | Sync engine: simpler, and the API is not I/O-bound on many concurrent upstream calls. Revisit only if profiling says so. |
| DB | PostgreSQL 16 | `NUMERIC` for money and source values; `JSONB` for run parameters and validation details |
| Python tooling | `uv` + `pyproject.toml` + `uv.lock`, Ruff (lint+format), mypy | Phase 1 runs mypy **strict on the whole backend**, tests included (with relaxed overrides for test helpers). |
| Analytics | Pure Python: `Decimal` for accounting, floats for statistics | **Deviation:** the plan named pandas, NumPy and scikit-learn. No phase needed them; Phase 6 fits its small models (ridge, Holt-Winters) in pure Python (§15.3). |
| Frontend | Next.js (App Router), React, TypeScript (strict), Tailwind CSS; charts as hand-built SVG | As briefed, except charts: Phase 3's single-series trend chart is plain SVG instead of Recharts (see §12.3). A charting library can still be added when a chart needs one. |
| API contract | FastAPI OpenAPI → `openapi-typescript` → `frontend/lib/api/schema.d.ts` | CI fails if the generated file is stale. This replaces "shared types" without a shared package. |
| Server state in UI | TanStack Query | Caching, loading and error states without hand-rolled hooks |
| Testing | pytest (+ `hypothesis` for metric edge cases), Vitest + Testing Library, Playwright (`--trace off` by default) | |
| Jobs | **CLI commands** (`finsight ingest …`), run by cron or a GitHub Actions schedule | **Deviation:** no Celery, Redis or Airflow. Ingestion volume (hundreds of companies, daily) does not justify them. |
| Reports | openpyxl (Excel) and ReportLab (PDF); CSV from the standard library | Added in Phase 7 (owner decision). Both are pure Python with no system libraries, so the API image is unchanged. |
| Packaging | Docker images for backend and frontend; `docker-compose.yml` for db + api + web | |
| CI | GitHub Actions: lint, type-check, unit tests, API tests against a Postgres service container, contract drift check, Playwright smoke | |

### Deviations from the proposed directory layout

* **No top-level `analytics/`.** Analytics live in `backend/app/analytics/` as a pure-function package. A second top-level Python package would need its own dependency set or `sys.path` tricks, with no benefit.
* **No top-level `database/`.** Alembic needs the SQLAlchemy metadata, so migrations live in `backend/alembic/`. There are **no seed files containing financial data**. Reference data (data-source registry, line-item definitions, XBRL concept mappings) ships as versioned files in `backend/app/reference/` and loads via migration or CLI.
* **`legacy/`** held the original script until Phase 6 compared it with the new forecasting ([FORECASTING.md §5](FORECASTING.md#5-compared-with-the-legacy-method)); it was then removed. Git history keeps it (last at commit `1d02d43`).

## 4. Target repository layout

```text
.
├── backend/
│   ├── pyproject.toml, uv.lock, Dockerfile, alembic.ini
│   ├── alembic/versions/
│   ├── app/
│   │   ├── main.py              # FastAPI app factory, middleware, routers
│   │   ├── core/                # settings (pydantic-settings), logging, errors, units/period types
│   │   ├── db/                  # engine, session, base metadata
│   │   ├── models/              # SQLAlchemy ORM models (one module per aggregate)
│   │   ├── schemas/             # Pydantic API schemas (request/response)
│   │   ├── api/v1/              # routers: companies, statements, metrics, comparisons, prices,
│   │   │                        #          portfolios, risk, forecasts, reports, data_sources, health
│   │   ├── services/            # use-case orchestration (DB → analytics → schema)
│   │   ├── analytics/
│   │   │   ├── financial_metrics/   # ratio definitions + calculators
│   │   │   ├── periods/             # fiscal period derivation (Q4, TTM, YTD differencing)
│   │   │   ├── portfolio/           # lots, cost basis, TWR, XIRR
│   │   │   ├── risk/                # volatility, drawdown, beta, Sharpe, concentration
│   │   │   └── forecasting/         # Phase 6 (built as top-level app/forecasting/, §15.1)
│   │   ├── ingestion/
│   │   │   ├── sec/                 # client (rate limit, User-Agent), submissions, companyfacts
│   │   │   ├── market/              # MarketDataProvider protocol + adapters
│   │   │   └── rates/               # risk-free rate (FRED/Treasury)
│   │   ├── transforms/          # raw facts → normalized values (versioned)
│   │   ├── validation/          # data-quality checks → validation_result
│   │   ├── reference/           # line_items.yaml, concept_map.yaml, data_sources.yaml
│   │   └── cli.py               # `finsight` Typer CLI
│   └── tests/
│       ├── unit/                # analytics/transforms, no DB
│       ├── integration/         # DB + services (Postgres service container)
│       ├── api/                 # HTTP-level contract tests
│       └── fixtures/sec/        # small, real SEC JSON excerpts with source URL + retrieval date
├── frontend/
│   ├── package.json, Dockerfile, next.config.ts, tailwind config
│   ├── app/                     # routes: / (overview), companies/[cik], compare, portfolios, risk,
│   │                            #         forecasting, reports, data-sources, settings
│   ├── features/                # feature-scoped components + hooks (company, portfolio, …)
│   ├── components/              # shared UI: Shell, Nav, KpiTile, DataTable, ChartFrame,
│   │                            #            MetricInfo (definition popover), FreshnessBadge
│   ├── lib/api/                 # generated schema.d.ts + typed fetch client
│   ├── lib/format/              # currency, %, ratio, large-number, date formatters (unit-tested)
│   └── tests/ + e2e/            # Vitest, Playwright
├── docs/
├── scripts/                     # dev helpers (generate API types, load fixtures)
├── .github/workflows/
├── docker-compose.yml
└── .env.example
```

## 5. Data flow and layers

1. **Raw (immutable).** Exactly what the source said, plus provenance (source, accession, retrieval time, ingestion run). Re-ingestion inserts new facts. It does not overwrite, except for exact duplicates, which are no-ops.
2. **Normalized.** Standardized line items per company and period, derived from raw facts by a **versioned** transform (`transform_version`). Each normalized value records which raw fact(s) it came from and how (`reported`, `derived_q4`, `ytd_difference`, `sum_of_components`).
3. **Analytics.** Ratios, returns and risk are computed on read by pure functions, from normalized values. They are not stored initially. This keeps a single source of truth and makes formula changes instant. A cache table can be added if latency requires it.
4. **Presentation.** API responses carry value, unit, period and provenance. The frontend formats.

Full schema: [DATA_DICTIONARY.md](DATA_DICTIONARY.md). API: [API_CONTRACTS.md](API_CONTRACTS.md).

## 6. Numeric conventions

* **Storage:** `NUMERIC` (no fixed scale) for every source value, price, quantity and money amount. Python reads these as `Decimal`.
* **Portfolio accounting** (cost basis, realized/unrealized P&L) uses `Decimal` end to end, so ledger totals reconcile exactly.
* **Statistical analytics** (returns, volatility, regressions) convert to `float64` at the analytics boundary. Results are reported with stated precision; they are estimates, not ledger values.
* **JSON:** numbers are emitted as JSON numbers. Monetary values are well within float64's exact-integer range (< 2^53). The API never rounds; the UI does.
* **Units:** every value carries `unit` (`USD`, `USD/shares`, `shares`, `pure`, `percent`) and `currency` where applicable. Ratios are returned as decimal fractions (`0.253`), never pre-multiplied percentages.

## 7. Configuration

Configuration uses `pydantic-settings`, read from environment variables; `.env` is used for local development only. See [.env.example](../.env.example) and [DEVELOPMENT_SETUP.md](DEVELOPMENT_SETUP.md). In Phase 1 the API starts with any configuration and **reports** missing or invalid settings (by name, never value) on `/api/v1/health`. From Phase 2, SEC ingestion will refuse to run without a valid `SEC_USER_AGENT`.

## 8. Security baseline

* Secrets only in the environment or a secret manager; `.env` is gitignored, and `.env.example` holds placeholders only.
* Pydantic validation on every input; CIK, ticker and date parameters use strict patterns and ranges.
* Errors use `application/problem+json` with a stable `type` and no stack traces or SQL. Details are logged server-side with a request ID.
* CORS: explicit allow-list from `CORS_ORIGINS` (no `*` with credentials).
* Rate limiting on shared deployments (Phase 8): every API request per client per minute, and report creation per hour, counted in process (§17.3).
* Outbound HTTP only to configured provider base URLs (no user-supplied URLs, so no SSRF surface).
* Logging never includes API keys, the SEC contact email, or portfolio contents.
* Dependency auditing in CI (`pip-audit --strict` on the locked Python packages, `npm audit --audit-level=high` on all frontend packages), plus Dependabot (Phase 8). Threat model and residual risks: [SECURITY.md](SECURITY.md).
* **Authentication:** none yet. Phase 4 adds portfolios **without** accounts: they are served only when `FINSIGHT_ENV` is `development` or `test`, and refused with 403 elsewhere (§13.2). Phase 8 ships shared deployments without accounts: they serve public SEC data and read-only demo portfolios, and keep everything else local-only (§17.1). Server-side sessions with per-user ownership checks on every portfolio query must come before private portfolios are served to anyone else. Decision recorded in [ROADMAP.md](ROADMAP.md#open-decisions).

## 9. Coding conventions

**Python**
* Ruff (format + lint, including `I`, `B`, `UP`, `S`, `C4`, `SIM`, `RUF`); mypy strict for the whole backend.
* Type hints everywhere; no bare `except`; domain errors are subclasses of `FinSightError`.
* Analytics functions take explicit inputs and return typed results. A result that cannot be computed returns a `MetricResult(value=None, status=…, reason=…)`; it never returns `0` and never raises for expected data gaps.
* Every metric or formula change updates [FINANCIAL_METHODOLOGY.md](FINANCIAL_METHODOLOGY.md) in the same PR and bumps the relevant `transform_version` / `METHODOLOGY_VERSION`.
* Tests: each metric gets a table of hand-computed cases, including zero, negative and missing denominators.

**TypeScript**
* `strict: true`; no `any`; named exports; components only format, never calculate.
* All number display goes through `lib/format` (one formatter per unit type).

**Git**
* Conventional Commits (`feat:`, `fix:`, `docs:`, `chore:`). Small PRs per phase step. Migrations are reviewed like code and never edited after merge.

**Data**
* No hand-entered financial values anywhere in the repo. Test fixtures are real excerpts with source URL and retrieval date, or synthetic data labelled `SYNTHETIC` in the file name and header.

## 10. What Phase 1 implements

Phase 1 is the application foundation: a real API, database and web app with no financial data. Everything below is in the code and covered by tests.

### 10.1 Runtime topology

```text
 browser ──► web (Next.js, :3000) ──HTTP GET──► api (FastAPI, :8000) ──► db (PostgreSQL 16)
                                                       ▲
                               migrate (alembic upgrade head, runs once) ──┘
```

`docker-compose.yml` starts `db`, then `migrate`, then `api` (only after `migrate` exits 0), then `web` (only after `api` is healthy). The browser calls the API directly; Next.js does not proxy it. The web app's pages are statically prerendered, and all data is fetched client-side through TanStack Query, so the UI can show loading, error and empty states for each request separately.

### 10.2 Backend layout as built

```text
backend/
├── pyproject.toml, uv.lock, Dockerfile, alembic.ini
├── alembic/env.py, alembic/versions/20261209_0001_provenance_foundation.py
├── app/
│   ├── main.py                  # create_app(): CORS, request-id middleware, routers, lifespan
│   ├── core/                    # config (pydantic-settings), logging (JSON), errors (problem+json),
│   │                            # request_context (request-id contextvar), version
│   ├── db/                      # Base + naming convention, engine factory, migration-state checks
│   ├── models/                  # DataSource, IngestionRun, ValidationResult
│   ├── schemas/                 # Pydantic response models
│   ├── services/                # health, data_sources, pipeline (DB → schema)
│   ├── api/openapi.py           # OpenAPI generation (documents errors as problem+json)
│   ├── api/v1/                  # health, metrics, data_sources, pipeline routers
│   ├── analytics/results.py     # MetricStatus + MetricResult contract
│   ├── analytics/financial_metrics/definitions.py   # registry of 10 metric definitions
│   ├── ingestion/__init__.py    # IMPLEMENTED_INGESTION = frozenset() (nothing yet)
│   └── scripts/export_openapi.py
└── tests/ unit/ · api/ · integration/ · test_startup.py
```

Not created yet, because nothing needs them: `periods/`, `portfolio/`, `risk/`, `forecasting/`, `transforms/`, `validation/`, `reference/` and `cli.py`.

### 10.3 Backend behaviour

* **App factory.** `create_app(settings)` builds an app from explicit settings, so tests create apps with no database, an unreachable database or a migrated test database, without touching the environment. Uvicorn runs it with `--factory`.
* **Database access.** A sync SQLAlchemy engine with `pool_pre_ping` and a bounded `connect_timeout`. When `DATABASE_URL` is unset there is no engine: database endpoints return 503 `database-not-configured`, and the rest of the API keeps working.
* **Health model.** `/health` never touches the database. `/health/database` connects, reads `alembic_version`, and compares it with the head revision of the migration scripts shipped in the image. It returns `healthy`, `not_configured`, `unavailable`, `migrations_pending` or `schema_mismatch`. [API_CONTRACTS.md §2.1](API_CONTRACTS.md#21-health) has the details.
* **Errors.** Every exception path ends in an RFC 9457 problem document with a `urn:finsight:problem:*` type and the request id. Database driver errors map to 503 `database-unavailable`; anything unexpected maps to 500 with no internals. The OpenAPI document is post-processed (`app/api/openapi.py`) so it describes these bodies as `application/problem+json`, which keeps the generated frontend types honest.
* **Logging.** One JSON object per line on stdout, with `request_id` on every record. Uvicorn's access log is replaced by a request log carrying method, path, status and duration. Query strings, headers and bodies are not logged.
* **Data-source status is computed, not stored.** `ingestion` comes from the code (`IMPLEMENTED_INGESTION`, empty in Phase 1), `configuration` from the settings validators, and `data_available` from the presence of a succeeded run. A source therefore cannot claim to have data that was never ingested.
* **Metric registry.** `METRIC_DEFINITIONS` is an immutable mapping of frozen dataclasses. Tests check that each definition's `methodology_reference` anchor exists in [FINANCIAL_METHODOLOGY.md](FINANCIAL_METHODOLOGY.md), so the code and the documentation cannot drift apart silently. No values are calculated.

### 10.4 Database

One migration, `0001`, creates `data_sources`, `ingestion_runs` and `validation_results`, with check constraints, foreign keys, indexes and timestamps. It also registers SEC EDGAR as a disabled source. Constraint and index names follow a fixed naming convention, so autogenerated migrations are stable. `alembic check` in CI fails if the models and migrations disagree. Column-level detail: [DATA_DICTIONARY.md](DATA_DICTIONARY.md#provenance-and-pipeline).

### 10.5 Frontend layout as built

```text
frontend/
├── app/                         # one route per navigation destination, plus not-found
│   ├── layout.tsx, providers.tsx (TanStack Query), globals.css (Tailwind v4 theme tokens)
│   └── page.tsx (Overview), companies/, comparisons/, portfolios/, risk/, forecasting/,
│       reports/, data-sources/, settings/
├── components/shell/            # AppShell (skip link, responsive sidebar, mobile menu), SideNav, StatusStrip
├── components/ui/               # Panel, PageHeader, StatusIndicator, QueryStates (loading/error/empty)
├── features/system/             # readiness ledger, module directory, data sources, pipeline runs, configuration
├── features/metrics/            # metric definition list (expandable rows)
├── features/modules/            # ModulePlaceholder: honest "planned for Phase N" pages (removed in Phase 7)
├── lib/api/                     # client.ts (openapi-fetch + ApiError), queries.ts, generated openapi.json + schema.d.ts
├── lib/format/                  # number, currency, percent and date formatters
├── lib/navigation.ts, lib/site.ts
├── tests/ (Vitest)  e2e/ (Playwright)
```

* **One API client.** `lib/api/client.ts` is the only module that performs HTTP requests. Its paths and response types come from the generated `schema.d.ts`, so a renamed field or removed endpoint is a type error. Failures become an `ApiError` with `kind` `unreachable` (network) or `http` (with the problem document).
* **Retries.** Queries retry up to twice on network errors and 5xx, never on 4xx. Status queries refresh every 30 s. Every panel has its own loading, error (with a Retry button) and empty state.
* **Infrastructure vs data.** The Overview separates *Infrastructure* (API, database, migrations, configuration) from *Financial data* (available data, sources, runs). A healthy stack still reads "None ingested yet", because that is the truth.
* **Unbuilt modules** showed what they would do, what they depended on and their phase, with no sample data. Phase 7 built the last one, and the placeholder was removed (§16.3).
* **Design tokens.** A dark, low-glare palette with one emerald accent reserved for healthy and available states, amber for warnings and red for failures. Type is IBM Plex Sans and Mono, bundled with `@fontsource` (no font CDN at build or run time), with tabular numerals.

### 10.6 Deviations from the Phase 0 plan

| Plan | Implemented | Why |
|---|---|---|
| `/health/ready` and `/meta` | `/health/database`; version data in `/health` | Readiness is about the database; a separate `/meta` duplicated `/health`. |
| `/data-sources/status` | A `status` object on each `/data-sources` item | One request gives the UI everything it needs, and status cannot be fetched out of sync with the source. |
| `/data-sources` and `/pipeline/runs` in Phase 2 | Phase 1, serving real (empty) tables | The Phase 1 brief asked for them; an empty run history is the honest initial state. |
| `data_source` columns `name`, `base_url`, `license_summary` … | `provider`, `source_name`, `source_type`, `enabled`, `configuration` (JSONB) | The Phase 1 brief specified these fields. Licence, attribution and URLs live in `configuration`. |
| Plural vs singular table names | Plural (`data_sources` …) | As specified in the Phase 1 brief. Later tables will follow the same convention. |
| Negative numbers "in parentheses or minus, per the setting" | Minus sign only | There is no settings store yet. Parentheses can be added with the Settings page in a later phase. |
| `pip-audit` / `npm audit` in Phase 1 CI | Not added | Not in the Phase 1 brief; see §8. |

## 11. What Phase 2 implements

Phase 2 adds the SEC EDGAR pipeline. Operational detail (configuration, CLI, run semantics, validation rules, live verification checklist) is in [SEC_INGESTION.md](SEC_INGESTION.md); tables are in [DATA_DICTIONARY.md](DATA_DICTIONARY.md#sec-pipeline-tables--implemented-phase-2); normalization rules are in [FINANCIAL_METHODOLOGY.md §2](FINANCIAL_METHODOLOGY.md#2-from-sec-facts-to-statements).

### 11.1 Backend layout added

```text
backend/app/
├── ingestion/sec/
│   ├── client.py        # fair-access HTTP client: required User-Agent, ≤5 req/s, retries, SEC hosts only
│   ├── errors.py        # configuration error and typed HTTP errors (not found, denied, rate limited, server, transport, invalid response)
│   ├── parsers.py       # ticker map, submissions and companyfacts JSON → typed records (Decimal values)
│   ├── repository.py    # idempotent upserts (ON CONFLICT) keyed on CIK, accession and fact_key
│   └── pipeline.py      # run tracking, incremental decisions, per-company transactions
├── transforms/
│   ├── periods.py       # duration classes and fiscal periods from dates and fiscal year end
│   └── sec_normalization.py   # selection, derived quarters, components, restatements
├── validation/sec_rules.py    # per-company validation records written to validation_results
├── reference/sec_mappings.py  # versioned concept-mapping registry (24 metrics, 47 mappings)
├── models/sec.py, schemas/companies.py, services/companies.py, api/v1/companies.py, api/v1/reference.py
└── cli.py               # `python -m app.cli sec …` (argparse)
```

Migration `0002` adds the nine SEC tables, extends `ingestion_runs` and `validation_results`, and enables the `sec_edgar` source. `httpx2` moved from a dev dependency to a runtime one.

### 11.2 How a run flows

The CLI resolves targets (CIK, or ticker through the stored ticker map), opens an `ingestion_runs` row, then processes each company in up to three transactions: submissions → profile, identifiers and filings; companyfacts → source document, raw facts, normalized facts and lineage; then validation results and status. A failure in the facts step leaves the committed metadata and marks the company `partial`. Runs still `running` six hours after they started (a crashed process) are closed as `failed` when the next run starts. Incremental runs skip the facts download when no new filing has arrived and the facts are not stale; `--force` re-fetches. `reprocess` re-normalizes stored raw facts without any network access.

The API only reads. It never calls the SEC, and the web app shows nothing that a run did not store.

### 11.3 Deviations from the Phase 0 plan

| Plan | Implemented | Why |
|---|---|---|
| `finsight` Typer CLI | `python -m app.cli sec …` with argparse | No new dependency for a dozen subcommands; exit codes are explicit (0 succeeded, 1 failed, 2 usage, 3 configuration, 4 partial). |
| `reference/concept_map.yaml`, `line_items.yaml` loaded into tables | A typed Python module, `reference/sec_mappings.py`, versioned by `MAPPING_VERSION` and exposed at `GET /reference/sec-mappings` | Type-checked, reviewed in diffs like code, and impossible to load half-way. Normalized rows record the mapping and normalization versions, so changing the registry is traceable. |
| `security` table with tickers | Tickers stored as `company_identifiers` history on the company | No market data exists yet; a securities table belongs with market data in a later phase. |
| Fixtures: real SEC JSON excerpts | Synthetic SEC-format fixtures (`SYNTHETIC_*`, CIKs 9990000001–3) built by a checked-in generator | SEC hosts were unreachable from the development environment, and no contact address was configured. The fixtures exercise the same edge cases and are never presented as company data. Real excerpts should be added once live access is verified. |
| `/companies/{cik}/values/{line_item}/lineage` | `/companies/{cik}/facts/{fact_id}/source` | Lineage belongs to a stored normalized fact, which already identifies metric and period. |

### 11.4 Frontend added

`features/companies/` (directory, profile, facts explorer with source panel, filings, data quality), `app/companies/[cik]/page.tsx`, and SEC-specific health, freshness and counters in `features/system/`. The company profile route sets `export const instant = false`: with `cacheComponents` enabled, a dynamic `[cik]` segment that has no static params cannot be prerendered, so this one route opts into blocking rendering.

## 12. What Phase 3 implements

Phase 3 computes company statements, ratios and comparisons from `normalized_facts`. Formulas and period rules are in [FINANCIAL_METHODOLOGY.md §3](FINANCIAL_METHODOLOGY.md#3-company-metrics); endpoint shapes are in [API_CONTRACTS.md §4](API_CONTRACTS.md#4-phase-3-endpoints-company-analytics-implemented). No table or migration was added: every value is computed on request from stored facts, so a re-normalization is reflected immediately.

### 12.1 Backend layout added

```text
backend/app/
├── analytics/
│   ├── financial_data.py            # CompanyFinancials: views (annual, quarterly, TTM), balances, opening balances, reporting currency
│   ├── results.py                   # MetricResult and MetricInputValue (exact Decimal values, inputs with fact ids)
│   └── financial_metrics/
│       ├── definitions.py           # 17 definitions (methodology 0.2), display formats
│       └── calculators.py           # one calculator per metric; statuses and reasons per §1 of the methodology
├── schemas/analytics.py, services/analytics.py
└── api/v1/companies.py (statements, metrics), api/v1/comparisons.py
```

The mapping registry gained short-term investments, receivables and inventory (`2026.12.2`, 27 metrics, 53 mappings); normalization moved to `sec-norm-1.1.0`.

### 12.2 Frontend added

`features/analytics/` (statements panel, ratios panel, metric popover, trend chart, view toggle, display labels), `features/companies/FactSource.tsx` (the source panel shared by facts and statements; it lists every fact behind a value, four for TTM), `features/companies/IngestedCompanies.tsx` (overview), and `features/comparisons/` (the Comparisons module, selection kept in `?ciks=&view=&fy=&fp=`, read with `useSearchParams` inside a Suspense boundary). Comparisons is now an available module in the navigation.

### 12.3 Deviations from the Phase 0 plan

| Plan | Implemented | Why |
|---|---|---|
| pandas/NumPy for analytics | Python `Decimal` over normalized facts | Ratios on a few dozen periods need exact decimal arithmetic, not vectorization; floats would make hand-checked values differ in the last digits. |
| Recharts | Hand-built SVG trend chart | One series per chart; the SVG implements the chart specification (validated series colour `#338ced` on the dark panel, 2px line, 8px markers with a surface ring, hairline grid, no legend for one series, crosshair tooltip that also follows the arrow keys, and a table of every value). |
| Statement keys `income`/`balance`/`cash_flow`, parameter `period` | `income_statement`/`balance_sheet`/`cash_flow_statement`, parameter `view` | The keys match the normalized `statement` column; `view` selects a series of periods, not one. |
| Statement cells embedding one source | Cells list fact ids, resolved by the Phase 2 source endpoint | A TTM value has four sources. |

### 12.4 End-to-end data

`backend/tests/e2e_seed.py` is a **test-only** seeder. It migrates a database whose name must end in `_e2e`, empties its ingestion tables and ingests the three SYNTHETIC fixture companies through the real pipeline, with the in-memory test transport. Production code has no path to it. CI runs it in the `e2e-seeded` job, checks that the frontend's captured API fixtures (`scripts/capture-analytics-fixtures.sh`) still match, and runs `frontend/e2e/seeded.spec.ts` with `E2E_SEEDED=1`. The default Playwright suite keeps running against the fresh, empty Compose stack.

## 13. What Phase 4 implements

Phase 4 adds stored daily prices and portfolios built from a transaction ledger. Price sources, the CSV format and the checks are in [MARKET_DATA.md](MARKET_DATA.md); accounting rules are in [FINANCIAL_METHODOLOGY.md §4](FINANCIAL_METHODOLOGY.md#4-portfolio-accounting); endpoints are in [API_CONTRACTS.md §5](API_CONTRACTS.md#5-phase-4-endpoints-market-data-and-portfolios-implemented); tables are in [DATA_DICTIONARY.md](DATA_DICTIONARY.md).

### 13.1 Backend layout added

```text
backend/app/
├── market_data/
│   ├── provider.py      # MarketDataProvider protocol, PriceBar/PriceFrame, symbol rules
│   ├── csv_prices.py    # strict CSV parser and CsvPriceProvider (source price_csv_import)
│   ├── tiingo.py        # Tiingo EOD adapter (source tiingo); unusable without the owner's key
│   ├── validation.py    # hard checks (row excluded) and warnings
│   ├── pipeline.py      # run-tracked import/refresh, upsert by (security, date, source)
│   ├── errors.py, cli.py
├── portfolio/accounting.py   # pure Decimal ledger replay, valuation, TWR, XIRR, benchmark
├── models/market.py, models/portfolio.py
├── schemas/market.py, schemas/portfolios.py
├── services/market.py, services/portfolios.py
└── api/v1/market.py, api/v1/portfolios.py
```

Migration `0003` adds `securities`, `market_prices`, `corporate_actions`, `portfolios` and `portfolio_transactions`; it also adds `validation_results.security_id`, the run types `price_import`/`price_refresh`, and registers the `price_csv_import` and `tiingo` sources.

### 13.2 Single owner, local only

There are no accounts yet, so there is no owner column: every portfolio belongs to the one person running the app. To stop that from leaking into a shared deployment:

* Every portfolio, security, price and import endpoint depends on `require_local_features`, which raises `403 local-only-feature` unless `FINSIGHT_ENV` is `development` or `test`. The detail names the setting, and the UI shows an explanation instead of an error.
* CORS allows `POST`, `PATCH` and `DELETE` only in those same environments. A production deployment stays read-only to browsers.
* Compose binds the API and web ports to `127.0.0.1`.
* The UI states the limitation on the Portfolios page.

Accounts (server-side sessions, an `owner_id` on `portfolios` checked by every query) are the first item before any shared deployment ([ROADMAP.md](ROADMAP.md#open-decisions)).

### 13.3 Frontend added

`features/portfolios/` holds the following, plus labels and form fields:

* the portfolio list and create form;
* the Prices panel: stored coverage per source, and the CSV import form;
* the portfolio page: summary, warnings, holdings with price source and staleness, performance, ledger with add and void, and settings with a delete that needs the typed name;
* `PerformanceChart.tsx`.

The `app/portfolios/[id]` route uses `export const instant = false`, like the company route. Data Sources shows price counts for the price sources and marks the CSV source as user-provided.

The performance chart is hand-built SVG, like the trend chart. It has two series: the portfolio in `#338ced` (solid) and the benchmark in `#e76624` (dashed). The two colours were validated together on the dark panel: CVD ΔE 27.5, normal-vision ΔE 33.3, both at least 3:1 contrast. The chart also has a legend, end labels, a crosshair tooltip that follows the arrow keys, and a table view.

### 13.4 Deviations from the Phase 0 plan

| Plan | Implemented | Why |
|---|---|---|
| One provider adapter (Tiingo or Alpha Vantage) | CSV import that works with no key, plus a Tiingo adapter that is off until configured | No paid provider, and no key or network access to `api.tiingo.com` in development. The CSV path makes the portfolio features usable and testable today; Tiingo is tested only against a fake transport. |
| Authentication in Phase 4 | Single implicit owner, local-only gating (§13.2) | Owner decision for this phase; accounts are deferred and are required before a shared deployment. |
| `yfinance_dev` adapter | Not built | Unofficial source; the CSV import covers the development need without one. |
| Exchange calendar for gap checks | Weekdays | No calendar dependency yet; holidays count as one-weekday gaps and are not warned about. |

### 13.5 End-to-end data

`backend/tests/e2e_seed.py` also imports two SYNTHETIC price series, `SYNTH-A` and `SYNTH-IDX`, through the real CSV pipeline. `frontend/e2e/portfolios.seeded.spec.ts` creates a portfolio in the browser and checks displayed values = API values = hand-computed values:

* holdings, cash, unrealized and realized gains;
* TWR +4.95% against the benchmark's +5.00%;
* an oversell refused;
* a void, and a delete.


## 14. What Phase 5 implements

Phase 5 adds historical risk measures for securities and portfolios, and the risk-free rate they need. Formulas and edge cases are in [FINANCIAL_METHODOLOGY.md §5](FINANCIAL_METHODOLOGY.md#5-risk-analytics); rate sources and checks in [MARKET_DATA.md §7](MARKET_DATA.md#7-reference-rates); endpoints in [API_CONTRACTS.md §6](API_CONTRACTS.md#6-phase-5-endpoints-risk-analytics-and-reference-rates-implemented); the table in [DATA_DICTIONARY.md](DATA_DICTIONARY.md#reference_rate_observations).

### 14.1 Backend layout added

```text
backend/app/
├── reference_rates/
│   ├── provider.py      # RateProvider protocol, RateObservation/RateFrame, series codes
│   ├── csv_rates.py     # strict CSV parser and CsvRateProvider (source rate_csv_import)
│   ├── fred.py          # FRED adapter (source fred); unusable without the owner's key; log redaction
│   ├── validation.py    # hard checks (row excluded) and warnings
│   ├── pipeline.py      # run-tracked import/refresh, upsert by (series, date, source)
│   ├── errors.py, cli.py
├── risk/
│   ├── calculators.py   # pure functions: returns, volatility, drawdown, Sharpe, beta, correlation,
│   │                    # downside, HHI concentration; RiskFreeRates lookup
│   └── sectors.py       # SIC divisions A–K
├── models/reference_rate.py
├── schemas/risk.py
├── services/reference_rates.py, services/risk.py
└── api/v1/risk.py
```

Migration `0004` adds `reference_rate_observations`, the run types `rate_import`/`rate_refresh`, the subject type `reference_rate`, and registers the `rate_csv_import` and `fred` sources. Risk measures are computed on read from stored prices, rates and the portfolio ledger; nothing derived is stored. Calculations use floats on purpose: they are statistics over prices, not money, and are rounded to 10 decimal places in responses (portfolio accounting stays in `Decimal`).

Every risk and rate endpoint is local-only, with the same `require_local_features` gate as portfolios (§13.2).

### 14.2 Frontend added

`features/risk/` holds the Risk analytics page (`app/risk`): security risk with a benchmark and window choice, a correlation matrix, and the risk-free rate panel with stored series and the CSV import. `PortfolioRiskPanel` adds measures, holding and sector concentration and holding weights to the portfolio page. An unavailable measure shows its reason and detail in place of a number ("Unavailable: no risk-free rate for this window"), never a zero or a dash alone. The window selector reuses the segmented control from company analytics. Data Sources shows rate counts for the rate sources.

### 14.3 Deviations from the Phase 0 plan

| Plan | Implemented | Why |
|---|---|---|
| FRED DTB3 as the risk-free source | CSV import that works with no key, plus a FRED adapter that is off until configured | Owner decision for this phase: no key is configured and `api.stlouisfed.org` is not reachable from development. FRED is tested only against a fake transport. |
| Window in trading days | Window in daily return observations from stored prices | There is no exchange calendar; counting stored observations is exact for whatever the source supplied. |

### 14.4 End-to-end data

`backend/tests/e2e_seed.py` adds three longer SYNTHETIC price series (`SYNTH-MKT`, `FXDV`, `FXIN`; 130 weekdays) and a SYNTHETIC `DTB3` series, all through the real CSV pipelines. `frontend/e2e/risk.seeded.spec.ts` checks that the browser shows exactly the API's measures for a security and a correlation matrix (where a short series limits only its own pairs), and that a portfolio built in the browser reports its measures and a sector HHI of 1 (both holdings are SIC division D).

## 15. What Phase 6 implements

Phase 6 adds forecasts of quarterly revenue and net income and of multi-day log returns. Every forecast is backtested walk-forward against naive baselines, and the verdict says when it does not beat them. Models, evaluation and the legacy comparison are in [FORECASTING.md](FORECASTING.md); the requirements in [FINANCIAL_METHODOLOGY.md §6](FINANCIAL_METHODOLOGY.md#6-forecasting); endpoints in [API_CONTRACTS.md §7](API_CONTRACTS.md#7-phase-6-endpoints-forecasting-implemented); tables in [DATA_DICTIONARY.md](DATA_DICTIONARY.md#forecasting--implemented-phase-6).

### 15.1 Backend layout added

```text
backend/app/
├── forecasting/
│   ├── linear.py        # least squares and ridge by normal equations (Gaussian elimination)
│   ├── levels.py        # seasonal naive, drift, additive Holt-Winters, ridge on seasonal lags
│   ├── returns.py       # zero return, historical mean, ridge on momentum (H-day log returns)
│   ├── evaluation.py    # walk-forward backtests, MAE/RMSE/bias/MASE/MAPE, verdicts, intervals
│   └── scenarios.py     # bull/bear growth shifts and the sensitivity table
├── models/forecast.py   # ForecastRun, ForecastPoint, ForecastEvaluation
├── schemas/forecasting.py
├── services/forecasting.py  # point-in-time quarterly series, run creation, realized values, accuracy
└── api/v1/forecasting.py
```

Migration `0005` adds `forecast_runs`, `forecast_points` and `forecast_evaluations`. A run stores what it was given and what it produced: inputs, assumptions, parameters, backtest records, limitations, the model and baseline forecasts with intervals, and the scenario paths. Sensitivity, realized values and the accuracy summary are computed on read, so a run gains its realized values when later filings or prices arrive without being rewritten.

The forecasting core sits beside `risk/` as a top-level package of pure functions. It imports nothing from the database layer, and its tests compare against hand-computed values. Fundamentals are built point in time: the history at each backtest origin uses only facts filed by then, and each value is the first-filed version. Later restatements are listed as inputs, not silently used.

All forecasting endpoints are local-only, with the same `require_local_features` gate as portfolios and risk (§13.2).

### 15.2 Frontend added

`features/forecasting/` holds the Forecasting page (`app/forecasting`). A form creates a run: target, company or security, model, horizon, as-of date and bull/bear shifts. A run list sits beside the selected run, which shows:

* a verdict that compares the model with the strongest baseline in words;
* an SVG chart of history, the model with its interval band and the dashed baseline, with a keyboard and pointer crosshair, a legend and a table view;
* the forecast, backtest, sensitivity and realized tables;
* inputs and limitations.

Deleting a run takes a two-step, named confirmation. The navigation entry is now available.

### 15.3 Deviations from the Phase 0 plan

| Plan | Implemented | Why |
|---|---|---|
| scikit-learn and statsmodels for models | Pure Python (ridge by normal equations, additive Holt-Winters by grid search) | Owner decision for this phase: no new dependencies. The models are small, and hand-computed tests pin them exactly. |
| `app/analytics/forecasting/` | `app/forecasting/` | Matches the layout of `risk/` and `portfolio/` as built. |
| Keep `legacy/` as the reference baseline | Removed after the comparison | Owner decision ([ROADMAP.md](ROADMAP.md#decisions-made)). The comparison script and results are recorded in [FORECASTING.md §5](FORECASTING.md#5-compared-with-the-legacy-method). |
| Statistical significance of "beats baseline" | Point comparison of backtest errors with a minimum number of origins | A test like Diebold-Mariano needs more origins than quarterly data gives. The limitation is stated on every run. |

### 15.4 End-to-end data

`backend/tests/e2e_seed.py` also ingests the SYNTHETIC `RETAIL` fixture company: seasonal quarters, with one restated quarter so point-in-time handling is visible. It adds `SYNTH-TREND`, 421 weekdays of SYNTHETIC regime-switching prices. `frontend/e2e/forecasting.seeded.spec.ts` creates a revenue run as of 2024-03-01 and checks the verdict, the restatement and the tables against the API. It also creates a return run and deletes it.

## 16. What Phase 7 implements

Phase 7 adds CSV, Excel and PDF reports for every analysis. Formats, gating and storage are in [REPORTS.md](REPORTS.md), endpoints in [API_CONTRACTS.md §8](API_CONTRACTS.md#8-phase-7-endpoints-reports-implemented), and the table in [DATA_DICTIONARY.md](DATA_DICTIONARY.md#reports--implemented-phase-7).

### 16.1 Backend layout added

```text
backend/app/
├── reports/
│   ├── document.py      # ReportDocument, Table, Column, Cell (typed values with notes), SourceUse
│   ├── policy.py        # ExportPolicy: which raw values may be exported, from data_sources
│   ├── builders.py      # one builder per report type, calling the same services as the API
│   ├── formatting.py    # machine values, display formats, units, formula-injection guard
│   ├── render_csv.py    # long format, one line per value
│   ├── render_xlsx.py   # openpyxl workbook with typed cells and number formats
│   └── render_pdf.py    # ReportLab landscape document, invariant output
├── models/report.py     # GeneratedReport
├── schemas/reports.py   # parameters per type (a union on `type`), ReportOut, catalog
├── services/reports.py  # create (build, render, hash, store), list, get, download, delete
└── api/v1/reports.py
```

Migration `0006` adds `generated_reports`. The builders turn service results into a document; they do not query the database for figures themselves. That is why a report's values are the page's values, and why the reconciliation tests compare each file with the matching endpoint. The renderers know nothing about finance: they turn typed cells (money, millions, per share, percent, multiple, date …) into each format.

Generation is synchronous, in the request: reports are small, and the owner chose no job queue. A size limit (10 MiB) bounds the work.

### 16.2 Access

Company and comparison reports use only public SEC data and are served in every environment. Portfolio, risk and forecast reports, and the report history, use the local-only gate of §13.2. A stored report remembers whether it is local only, so `GET /reports/{id}` and its download apply the same rule.

CORS was **not** relaxed: shared deployments still allow only `GET` from the browser (§13.2). In a shared deployment, company and comparison reports can be created by a direct request or from a web app served on the API's origin. Report creation there needs rate limiting and retention first (Phase 8).

### 16.3 Frontend added

`features/reports/` holds the Reports page (`app/reports`): a form for any report type, the export policy, and the stored history with download, SHA-256 and a two-step delete. `ExportMenu` adds an export form to the company statements panel, the comparison, each portfolio and its risk panel, the security risk view and each forecast run. Every page is now built, so the placeholder for unbuilt modules was removed.

### 16.4 Deviations from the Phase 0 plan

| Plan | Implemented | Why |
|---|---|---|
| `POST /reports` → `202` with a job id | `201` with the finished report | Generation takes well under a second; the owner chose synchronous generation without a queue. |
| `storage_path` to a file on disk | The bytes in `generated_reports.content`, checked against `sha256` by the database | One store to back up; a file and its checksum cannot drift apart. |
| Exports exclude every non-redistributable source | The owner's own CSV imports are exported, labelled user-provided | Owner decision: they are the owner's data. Licensed providers (Tiingo, FRED) are still withheld. |

### 16.5 End-to-end data

`frontend/e2e/reports.seeded.spec.ts` uses the existing seed. It exports a company summary and a portfolio from their pages and checks the downloaded CSV against the API. It creates a comparison PDF on the Reports page and checks that a download from the history has the stored SHA-256.

## 17. What Phase 8 implements

Phase 8 makes FinSight deployable on a shared server without accounts. Operation is in [DEPLOYMENT.md](DEPLOYMENT.md), the threat model in [SECURITY.md](SECURITY.md), measurements in [PERFORMANCE.md](PERFORMANCE.md), and the API changes in [API_CONTRACTS.md §9](API_CONTRACTS.md#9-phase-8-changes-shared-deployments-implemented).

### 17.1 Access on a shared deployment

The owner chose no login. A shared deployment runs with `FINSIGHT_ENV=production`, and each route is either public or local-only:

* **Public:** SEC company data, comparisons, metric definitions, data sources, pipeline runs, health, and **demo portfolios** (`portfolios.is_demo`), read only. Their holdings, ledger, performance, risk and reports are served. Creating, changing or deleting anything is refused.
* **Local-only (403 `local-only-feature`):** every other portfolio, price and rate imports, the securities list and price history, security risk and correlation, reference rates, forecasting and the report history. An unknown portfolio id gets the same 403 as a private one, so ids cannot be probed.

`api/deps.py` holds the two gates: `require_local_features` (Phase 4) and `require_local_or_demo_portfolio`, which loads the portfolio's demo flag before the handler runs. `is_demo` is in no request schema: only the operator's CLI sets it. `backend/tests/api/test_public_access.py` lists every operation in the OpenAPI document as public or local-only and fails on any it does not know.

Public holdings leave out raw prices from sources whose licence forbids redistribution, with a `prices_withheld` warning (the same rule as exports, [REPORTS.md §3](REPORTS.md)). Reports on demo portfolios are public, and a stored report still records whether it is local only.

### 17.2 Demo environment

```text
backend/app/demo/
├── synthetic.py   # deterministic one-factor price model; DEMO-INDEX, -GROWTH, -VALUE, -BOND
├── seed.py        # seed (through the price pipeline, run-tracked), status, remove
└── cli.py         # python -m app.cli demo seed [--replace] | status | remove
```

Migration `0007` registers the `demo_synthetic` source (synthetic, redistribution allowed, because nobody else owns invented prices). Prices come from `random.Random` with a fixed seed over the 756 weekdays before the end date, so every deployment shows the same history. Names end in `(SYNTHETIC)` and symbols start with `DEMO-`, so they cannot be confused with real tickers; synthetic prices are never attached to a real security. The seeder refuses to overwrite a security or portfolio it did not create, and `remove` deletes only the demo. `deploy/seed-demo.sh` ingests real SEC companies first (`deploy/demo-companies.txt`), and stops with exit 3 if `SEC_USER_AGENT` is not set.

### 17.3 Hardening

```text
backend/app/core/rate_limit.py   # fixed-window counter per key, bounded memory
backend/app/reports/cli.py       # python -m app.cli reports prune
```

`app/main.py` adds four middlewares, from outermost to innermost:

1. request context (request id, logging);
2. security headers: `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and a CSP of `default-src 'none'` on API responses;
3. rate limiting: shared deployments only; health checks exempt; 429 with `Retry-After`;
4. conditional GET: an ETag on successful JSON `GET`s, 304 on a match, `no-store` on errors and health.

On a shared deployment, request bodies are limited to 64 KiB (8 MiB locally, for CSV imports), and the Swagger UI and ReDoc are not served. Report creation has its own hourly limit, and creating a report there first deletes reports older than `REPORT_RETENTION_DAYS`.

Counters live in memory, so the API runs as one uvicorn process. Client addresses come from `X-Forwarded-For` only on connections from Caddy's fixed address (`--forwarded-allow-ips`).

### 17.4 Deployment

```text
deploy/
├── docker-compose.prod.yml   # caddy, web, api, migrate, db, backup; fixed edge-network addresses
├── Caddyfile                 # automatic HTTPS; /api/* → api, everything else → web; headers
├── backup.sh                 # daily pg_dump (custom format), retention by age
├── seed-demo.sh              # SEC demo companies (needs SEC_USER_AGENT) + synthetic demo
├── smoke-test.sh             # checks a deployment from outside; creates nothing
├── demo-companies.txt
└── .env.example
```

The web app and the API share one origin, so the web build uses an empty `NEXT_PUBLIC_API_BASE_URL` (requests go to `/api/v1/…` on the same host) and the browser needs no CORS. Only Caddy publishes ports. The database is reachable only from containers on the `data` network, and neither its port nor the API's is published.

### 17.5 Performance

`backend/tests/perf/scaled.py` builds a scaled synthetic dataset (cloned fixture companies with 98xxxxxxxx CIKs, 60 securities over ten years, a 600-transaction portfolio) in a separate database and measures endpoints with query counts and EXPLAIN plans. The changes are listed in [PERFORMANCE.md §3](PERFORMANCE.md#3-what-changed); no index was added.

### 17.6 Frontend added

* Portfolios on a shared deployment show the demo notice and no create, edit, import or delete controls (`read_only`), and say when prices are withheld.
* Data Sources marks synthetic sources "Synthetic, not market data".
* Settings and error messages name the same-origin API instead of an empty URL.
* The risk page's local-only notice links to Portfolios, where the demo portfolio has a risk panel.

### 17.7 Deviations from the Phase 0 plan

| Plan | Implemented | Why |
|---|---|---|
| Authentication before any shared deployment | No login; public data and read-only demo portfolios only | Owner decision. Private features stay local-only, which is enforced and audited per endpoint. |
| Rate limiting on expensive endpoints only | Every API request per client, plus report creation per hour | Without accounts, the client address is the only key; one limit for everything is simpler to reason about. |
| `npm audit --omit=dev` | `npm audit --audit-level=high` on all packages | Development dependencies run in CI and on developers' machines too. |

### 17.8 End-to-end data

The CI job `deploy` builds the production stack on `localhost`, checks the SEC refusal, seeds the demo with `--skip-sec`, runs `deploy/smoke-test.sh` and checks that a backup was written. `backend/tests/integration/test_demo_seed.py` checks that a production-mode client serves the seeded demo read only.
