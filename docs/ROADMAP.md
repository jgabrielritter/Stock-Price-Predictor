# FinSight Roadmap

Each phase ends with something that **works end to end**, is tested in CI, and is documented. A phase is complete only when its exit criteria are verified by commands that were actually run, not by inspection.

## Phase 0 — Audit and architecture ✅ (this change)
Delivered: [PROJECT_AUDIT.md](PROJECT_AUDIT.md), [ARCHITECTURE.md](ARCHITECTURE.md), [DATA_DICTIONARY.md](DATA_DICTIONARY.md), [DATA_SOURCES.md](DATA_SOURCES.md), [FINANCIAL_METHODOLOGY.md](FINANCIAL_METHODOLOGY.md), [API_CONTRACTS.md](API_CONTRACTS.md), [DEVELOPMENT_SETUP.md](DEVELOPMENT_SETUP.md), the legacy script relocated to `legacy/` with pinned deps and a reproducible audit script, the README rewritten, and `.env.example`.

## Phase 1 — Foundation
**Goal:** an empty-but-real application. `docker compose up` gives a web shell talking to an API backed by a migrated Postgres, and CI is green.

1. `backend/`: `pyproject.toml` (uv), FastAPI app factory, `pydantic-settings` config, structured logging with request IDs, problem+json error handlers, CORS allow-list.
2. DB: SQLAlchemy 2.0 base, session management, Alembic. First migration: `data_source`, `ingestion_run`, `validation_result` (the provenance backbone).
3. Endpoints: `/health`, `/health/ready`, `/meta`, `/metrics/definitions`, the last backed by a metric registry with definitions only, no calculations yet.
4. `analytics/` package skeleton with `MetricResult` and status enums, plus unit tests of the result contract.
5. `frontend/`: Next.js (App Router, TS strict, Tailwind), dark theme tokens, app shell with the nine-item navigation, Overview page showing API health and `/meta`. Other pages are honest "Not built yet — Phase N" placeholders; no fake charts.
6. `lib/format` with tested formatters (currency, %, ratio, compact large numbers, dates, negatives in parentheses or minus, per the setting).
7. Generated API types (`openapi-typescript`) plus a CI drift check.
8. `docker-compose.yml` (postgres, api, web), Dockerfiles, `.env.example` updated.
9. GitHub Actions: ruff, mypy, pytest (Postgres service), eslint, tsc, vitest, Playwright smoke (shell loads, health shows OK), pip-audit and npm audit.

**Exit criteria:** fresh clone → `docker compose up` → shell at `localhost:3000` shows "API: healthy, DB: migrated"; CI green; `DEVELOPMENT_SETUP.md` steps verified on a clean checkout.

## Phase 2 — SEC financial data pipeline
1. SEC client: User-Agent from config, ≤ 5 req/s token bucket, retries with backoff, typed errors.
2. Ticker/CIK/exchange load → `company`, `security`.
3. Submissions → `company` profile and `filing`.
4. Companyfacts → `financial_fact` (raw, idempotent upserts).
5. Reference data: `line_item_definition`, `concept_mapping` (us-gaap, ~30 line items).
6. Transform v1 → `financial_value` + lineage: period derivation, Q4, YTD differencing, restatement flags.
7. Validation checks ([DATA_SOURCES.md §4](DATA_SOURCES.md#4-data-integrity-checks-phase-2)) → `validation_result`.
8. CLI: `finsight ingest sec --cik …`, `--tickers-file`, `finsight validate`.
9. API: `/data-sources`, `/data-sources/status`, `/pipeline/runs`. UI: **Data Sources** page (freshness, runs, open issues).
10. Tests: transforms run against **real, committed SEC JSON excerpts** for 5–8 companies chosen to cover edge cases (Sept FY end, 52/53-week year, bank, restater, negative equity, pre-ASC 606 history). Each fixture records its URL and retrieval date.

**Exit:** ingest the fixture companies from the live SEC API (needs network access), with zero validation *errors* and warnings explained; integration tests pass.

## Phase 3 — Company analytics
Ratio calculators per [FINANCIAL_METHODOLOGY.md §3](FINANCIAL_METHODOLOGY.md#3-company-metrics), with hand-computed test tables. Statement, metric, lineage and comparison endpoints. UI: company search, profile, statements (annual/quarterly/TTM toggle), ratio trends, the "how is this calculated?" popover, value lineage drawer, comparison view with alignment warnings. Overview dashboard populated with **only** real ingested companies.

**Exit:** Playwright flow: search → company → statements → metric popover → compare two companies; displayed values equal API values equal hand-checked SEC values for two fixture companies.

## Phase 4 — Market data and portfolios
`MarketDataProvider` with the chosen provider adapter, `market_price` ingestion with validation, benchmark ETF. Portfolio ledger, FIFO/average cost, realized/unrealized P&L, TWR, XIRR, benchmark comparison. **Authentication before any shared deployment.**

## Phase 5 — Risk analytics
Volatility, drawdown, beta, correlation matrix, Sharpe (FRED DTB3), concentration (holding and SIC sector), downside stats, for securities and portfolios.

## Phase 6 — Forecasting
Walk-forward framework, baselines, revenue and earnings forecasts (seasonal naive, ETS, regularized regression on lags), return forecasts with honest baseline comparison, scenarios and sensitivity, accuracy tracking. A write-up compares against the legacy method using `legacy/audit/`. Then retire `legacy/`.

## Phase 7 — Reporting
CSV/XLSX/PDF for company summary, comparison, portfolio, risk and forecast. Methodology/sources/limitations appendix. Export gating by `redistribution_allowed`. Reconciliation tests.

## Phase 8 — Production readiness
Performance (query plans, caching), security review (threat model, dependency audit, auth hardening), deployment config, screenshots, demo environment with clearly labelled demo portfolio, documentation pass.

---

## Open decisions

| # | Decision | Needed by | Recommendation |
|---|---|---|---|
| 1 | Keep **GPL-3.0** or relicense (owner is sole author) | Phase 1 | Owner's choice. MIT/Apache-2.0 are more common for portfolio projects; GPL-3.0 is fine if copyleft is intended. |
| 2 | **Market-data provider** and account | Phase 4 (earlier if prices are wanted on the overview) | Tiingo free tier for development |
| 3 | **Deployment visibility** (private vs public demo) | Phase 4 | Private until a provider license permits display; a public demo can show SEC fundamentals only |
| 4 | **`SEC_USER_AGENT` contact** | Phase 2 | A dedicated project email, not a personal one |
| 5 | **Authentication** approach | Phase 4 | Server-side sessions (e.g. via an auth library compatible with FastAPI) with per-user portfolio ownership |
| 6 | **Hosting** target | Phase 8 | Decide later; Docker images keep options open |
| 7 | **Cloud session network access** for `data.sec.gov`, `www.sec.gov`, the price provider and `api.stlouisfed.org` | Phase 2 | Add these hosts to the environment allowlist when Phase 2 starts |
| 8 | Fate of `legacy/` after Phase 6 | Phase 6 | Remove; the audit document preserves the findings |
