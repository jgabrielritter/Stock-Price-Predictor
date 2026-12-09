# FinSight Architecture

Status: **Proposed (Phase 0)**. Nothing below is implemented yet except `docs/` and `legacy/`.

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
| Python tooling | `uv` + `pyproject.toml` + `uv.lock`, Ruff (lint+format), mypy (strict on `analytics/`) | |
| Analytics | pandas, NumPy, scikit-learn (Phase 6 only), statsmodels only if needed | |
| Frontend | Next.js (App Router), React, TypeScript (strict), Tailwind CSS, Recharts | As briefed |
| API contract | FastAPI OpenAPI → `openapi-typescript` → `frontend/lib/api/schema.d.ts` | CI fails if the generated file is stale. This replaces "shared types" without a shared package. |
| Server state in UI | TanStack Query | Caching, loading and error states without hand-rolled hooks |
| Testing | pytest (+ `hypothesis` for metric edge cases), Vitest + Testing Library, Playwright (`--trace off` by default) | |
| Jobs | **CLI commands** (`finsight ingest …`), run by cron or a GitHub Actions schedule | **Deviation:** no Celery, Redis or Airflow. Ingestion volume (hundreds of companies, daily) does not justify them. |
| Packaging | Docker images for backend and frontend; `docker-compose.yml` for db + api + web | |
| CI | GitHub Actions: lint, type-check, unit tests, API tests against a Postgres service container, contract drift check, Playwright smoke | |

### Deviations from the proposed directory layout

* **No top-level `analytics/`.** Analytics live in `backend/app/analytics/` as a pure-function package. A second top-level Python package would need its own dependency set or `sys.path` tricks, with no benefit.
* **No top-level `database/`.** Alembic needs the SQLAlchemy metadata, so migrations live in `backend/alembic/`. There are **no seed files containing financial data**. Reference data (data-source registry, line-item definitions, XBRL concept mappings) ships as versioned files in `backend/app/reference/` and loads via migration or CLI.
* **`legacy/`** holds the original script until Phase 6 supersedes it.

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
│   │   │   └── forecasting/         # Phase 6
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
├── legacy/                      # original script + audit reproduction (removed after Phase 6)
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

Configuration uses `pydantic-settings`, read from environment variables; `.env` is used for local development only. See [.env.example](../.env.example) and [DEVELOPMENT_SETUP.md](DEVELOPMENT_SETUP.md). The app refuses to start without `SEC_USER_AGENT` when SEC ingestion is enabled.

## 8. Security baseline

* Secrets only in the environment or a secret manager; `.env` is gitignored, and `.env.example` holds placeholders only.
* Pydantic validation on every input; CIK, ticker and date parameters use strict patterns and ranges.
* Errors use `application/problem+json` with a stable `type` and no stack traces or SQL. Details are logged server-side with a request ID.
* CORS: explicit allow-list from `CORS_ORIGINS` (no `*` with credentials).
* Rate limiting on expensive endpoints (comparisons, reports, forecast runs), in process at first.
* Outbound HTTP only to configured provider base URLs (no user-supplied URLs, so no SSRF surface).
* Logging never includes API keys, the SEC contact email, or portfolio contents.
* Dependency auditing in CI (`pip-audit`, `npm audit --omit=dev`), plus Dependabot.
* **Authentication:** none in Phases 1–3 (read-only public data). Before portfolios are exposed on a shared deployment (Phase 4), add server-side sessions with per-user ownership checks on every portfolio query. Decision recorded in [ROADMAP.md](ROADMAP.md#open-decisions).

## 9. Coding conventions

**Python**
* Ruff (format + lint, including `I`, `B`, `UP`, `S`); mypy strict for `analytics/`, `transforms/` and `core/`.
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
