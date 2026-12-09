# FinSight Roadmap

Each phase ends with something that **works end to end**, is tested in CI, and is documented. A phase is complete only when its exit criteria are verified by commands that were actually run, not by inspection.

## Phase 0 — Audit and architecture ✅
Delivered: [PROJECT_AUDIT.md](PROJECT_AUDIT.md), [ARCHITECTURE.md](ARCHITECTURE.md), [DATA_DICTIONARY.md](DATA_DICTIONARY.md), [DATA_SOURCES.md](DATA_SOURCES.md), [FINANCIAL_METHODOLOGY.md](FINANCIAL_METHODOLOGY.md), [API_CONTRACTS.md](API_CONTRACTS.md), [DEVELOPMENT_SETUP.md](DEVELOPMENT_SETUP.md), the legacy script relocated to `legacy/` with pinned deps and a reproducible audit script, the README rewritten, and `.env.example`.

## Phase 1 — Foundation ✅
**Goal:** an empty-but-real application. `docker compose up` gives a web shell talking to an API backed by a migrated Postgres, and CI is green.

Delivered (details in [ARCHITECTURE.md §10](ARCHITECTURE.md#10-what-phase-1-implements)):

1. `backend/`: uv project, FastAPI app factory, `pydantic-settings` config with validation of `SEC_USER_AGENT` (no invented contact; placeholders rejected), JSON logging with request ids, problem+json errors, CORS allow-list.
2. Database: SQLAlchemy 2.0, Alembic with a naming convention, migration `0001` creating `data_sources`, `ingestion_runs` and `validation_results`, and registering SEC EDGAR as a disabled source.
3. Endpoints: `/health`, `/health/database` (healthy, not configured, unavailable, migrations pending, schema mismatch), `/metrics/definitions[/{id}]`, `/data-sources`, `/pipeline/runs[/{id}]`.
4. `analytics/`: `MetricResult` and `MetricStatus` contract; a registry of 10 metric **definitions**, with no calculations.
5. `frontend/`: Next.js, TypeScript strict, Tailwind v4, dark theme; app shell with nine destinations; Overview separating infrastructure health from data availability; Data Sources and Settings pages backed by the API; honest placeholders for the six unbuilt modules.
6. `lib/format` with tested formatters.
7. OpenAPI → TypeScript generation, with a CI drift check.
8. `docker-compose.yml` (db, one-shot migrate, api, web) with health checks and dependency ordering; multi-stage, non-root Dockerfiles; `.env.example`.
9. GitHub Actions: backend (ruff, mypy strict, migration round trip, `alembic check`, pytest on PostgreSQL), frontend (ESLint, tsc, Vitest, build), API contract drift, and the Compose stack with Playwright plus a database-outage check.

**Exit criteria (verified):** a fresh clone with no `.env` → `docker compose up --build` → all services healthy, migration job exited 0 → the Overview shows API online, database healthy and "None ingested yet"; Playwright passes against that stack; the `DEVELOPMENT_SETUP.md` commands were run on a clean checkout.

Not done in Phase 1, by decision: `pip-audit` / `npm audit` in CI (moved to Phase 8); negative numbers in parentheses (needs a settings store); authentication (Phase 4).

## Phase 2 — SEC financial data pipeline
1. SEC client: User-Agent from config (refuse to run while `SEC_USER_AGENT` is missing or a placeholder), ≤ 5 req/s token bucket, retries with backoff, typed errors.
2. Ticker/CIK/exchange load → `company`, `security`.
3. Submissions → `company` profile and `filing`.
4. Companyfacts → `financial_fact` (raw, idempotent upserts).
5. Reference data: `line_item_definition`, `concept_mapping` (us-gaap, ~30 line items).
6. Transform v1 → `financial_value` + lineage: period derivation, Q4, YTD differencing, restatement flags.
7. Validation checks ([DATA_SOURCES.md §4](DATA_SOURCES.md#4-data-integrity-checks-phase-2)) → `validation_result`.
8. CLI: `finsight ingest sec --cik …`, `--tickers-file`, `finsight validate`.
9. API: register SEC ingestion in `IMPLEMENTED_INGESTION`; add freshness and open validation issues to each source's `status`. UI: extend the existing **Data Sources** page with freshness and open issues.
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

## Decisions made

| Decision | Outcome | When |
|---|---|---|
| Licence | **GPL-3.0 retained** | Phase 1 |
| Project visibility | **Public portfolio project** | Phase 1 |
| Initial data source | **SEC EDGAR** | Phase 1 |
| Market data | **No paid provider for now**; nothing may assume market prices are available | Phase 1 |

## Open decisions

| # | Decision | Needed by | Recommendation |
|---|---|---|---|
| 1 | **`SEC_USER_AGENT` contact email** (blocks Phase 2 ingestion; FinSight will not invent one) | Phase 2 | A dedicated project address you control, not a personal one |
| 2 | **Cloud session network access** to `data.sec.gov` and `www.sec.gov` (blocked today) | Phase 2 | Add both hosts to the environment allowlist when Phase 2 starts. CI does not need them. |
| 3 | **Market-data source** for Phase 4, within the no-paid-provider constraint | Phase 4 | Re-evaluate free tiers and their display/redistribution terms then; a public demo can show SEC fundamentals without any price data |
| 4 | **Authentication** approach | Phase 4 | Server-side sessions with per-user portfolio ownership |
| 5 | **Hosting** target (also decides how `NEXT_PUBLIC_API_BASE_URL` is supplied) | Phase 8 | Decide later; Docker images keep options open |
| 6 | Fate of `legacy/` after Phase 6 | Phase 6 | Remove; the audit document preserves the findings |
