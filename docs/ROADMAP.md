# FinSight Roadmap

Each phase ends with something that **works end to end**, is tested in CI, and is documented. A phase is complete only when its exit criteria are verified by commands that were actually run, not by inspection.

## Phase 0 — Audit and architecture ✅
Delivered: [PROJECT_AUDIT.md](PROJECT_AUDIT.md), [ARCHITECTURE.md](ARCHITECTURE.md), [DATA_DICTIONARY.md](DATA_DICTIONARY.md), [DATA_SOURCES.md](DATA_SOURCES.md), [FINANCIAL_METHODOLOGY.md](FINANCIAL_METHODOLOGY.md), [API_CONTRACTS.md](API_CONTRACTS.md), [DEVELOPMENT_SETUP.md](DEVELOPMENT_SETUP.md), the legacy script relocated to `legacy/` with pinned deps and a reproducible audit script (removed after Phase 6), the README rewritten, and `.env.example`.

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

## Phase 2 — SEC financial data pipeline — built; live verification pending
**Goal:** reliable, traceable SEC financial data in the database, with its quality visible.

Delivered (details in [ARCHITECTURE.md §11](ARCHITECTURE.md#11-what-phase-2-implements) and [SEC_INGESTION.md](SEC_INGESTION.md)):

1. SEC client: User-Agent from config (refuses to run while `SEC_USER_AGENT` is missing or a placeholder), ≤ 5 req/s spacing, retries with backoff on 429/5xx/timeouts, no retry on 403/404, SEC hosts only, typed errors.
2. Company registry keyed on CIK, with ticker, name and exchange history (`companies`, `company_identifiers`) and the SEC ticker map (`sec_ticker_map`). No `security` table yet (see ARCHITECTURE §11.3).
3. Submissions → company profile and `sec_filings`, including older filing pages on request.
4. Companyfacts → `sec_source_documents` (compressed, hashed, append-only) and `sec_raw_facts` (unaltered, idempotent).
5. Mapping registry `reference/sec_mappings.py`: 24 metrics, 47 us-gaap concept mappings with priorities and accounting meaning, plus excluded concepts with reasons.
6. Normalization v1 → `normalized_facts` + `normalized_fact_sources`: fiscal periods from dates, derived Q2/Q3/Q4, `latest_filed` selection with restatement flags, conflict detection, component derivations.
7. Validation → `validation_results` ([SEC_INGESTION.md §6](SEC_INGESTION.md#6-validation)).
8. CLI: `python -m app.cli sec refresh-tickers | resolve | ingest | refresh-metadata | refresh-facts | reprocess | status`, with exit codes; incremental by default, `--force` to re-fetch.
9. API: six company endpoints, the mapping registry endpoint, and SEC health, counts, freshness, open issues and recent errors on `/data-sources`. UI: company directory and profile with facts, source lineage, filings and data quality; Data Sources and pipeline monitoring extended.
10. Tests: synthetic SEC-format fixtures (see deviation below), pytest for client, parsers, periods, normalization, pipeline, CLI, schema and API; Vitest and Playwright for the new pages; CI checks the fixtures against their generator and the CLI's refusal without a contact address.

**Deviation:** item 10 planned real, committed SEC JSON excerpts. They could not be retrieved (SEC hosts blocked in the development environment, no contact address configured), so the tests use **synthetic** fixtures labelled `SYNTHETIC` that reproduce the planned edge cases. They are not company data.

**Exit criteria:** integration tests pass — **met** (offline). Ingest real companies from the live SEC API with zero validation errors and warnings explained — **not met yet**: it needs open decisions 1 and 2. The checklist is in [SEC_INGESTION.md §9](SEC_INGESTION.md#9-live-verification-checklist). Phase 2 should not be marked ✅ until it has been run, and real SEC excerpts should then replace or complement the synthetic fixtures.

## Phase 3 — Company analytics — built; live verification pending
**Goal:** company statements, ratios and comparisons computed only from ingested data, each value traceable to its SEC filings and its formula.

Delivered (details in [ARCHITECTURE.md §12](ARCHITECTURE.md#12-what-phase-3-implements)):

1. Mappings 2026.12.2 / normalization sec-norm-1.1.0: short-term investments, accounts receivable and inventory (27 metrics, 53 mappings). Existing databases need `python -m app.cli sec reprocess` ([SEC_INGESTION.md](SEC_INGESTION.md)).
2. `analytics/financial_data.py`: annual, quarterly and TTM views over normalized facts, opening balances, reporting currency, company-level applicability.
3. Seventeen calculators per [FINANCIAL_METHODOLOGY.md §3](FINANCIAL_METHODOLOGY.md#3-company-metrics) (methodology 0.2), exact decimals, every result listing its inputs and their fact ids. Hand-computed test tables in `backend/tests/unit/test_company_metrics.py`, repeated end to end through the API in `backend/tests/api/test_analytics.py`.
4. Endpoints: `/companies/{cik}/statements/{statement}`, `/companies/{cik}/metrics`, `/comparisons` ([API_CONTRACTS.md §4](API_CONTRACTS.md#4-phase-3-endpoints-company-analytics-implemented)). Lineage is the Phase 2 fact source endpoint; a TTM value links its four quarters.
5. UI: statements with an annual/quarterly/TTM toggle and a source panel (the value lineage drawer); ratio table by category; "How is this calculated?" popover; trend chart with keyboard-readable tooltip and a table of every value with its reason; inputs linked to their sources; the Comparisons module (2–6 companies, URL state, alignment warnings); the Overview lists only ingested companies.
6. Tests: Vitest on API responses captured from the synthetic fixtures (CI checks they still match the API), and a seeded Playwright flow against a throwaway `_e2e` database loaded by a test-only seeder.

**Deviation:** the trend chart is hand-built SVG instead of the Recharts planned in the README stack: one series per chart did not justify the dependency, and the SVG follows the project's chart specification (validated series colour, 2px line, ringed markers, hairline grid, keyboard tooltip, table view).

**Exit criteria:** the Playwright flow search → company → statements → metric popover → compare two companies, with displayed values = API values = hand-checked values for two fixture companies — **met for the SYNTHETIC fixture companies** (`frontend/e2e/seeded.spec.ts`, CI job `e2e-seeded`). The same check on **real SEC data** is **not met yet**: it depends on Phase 2's live verification (open decisions 1 and 2). Phase 3 should not be marked ✅ until two real companies have been ingested and hand-checked against their filings.

## Phase 4 — Market data and portfolios — built, local only; live price provider pending
**Goal:** stored daily prices with their source, and portfolios whose holdings and returns are computed from a transaction ledger.

Owner decisions for this phase (2026-12-14): prices from a **CSV import plus a Tiingo adapter** (no paid provider); **a single owner, local only**, with accounts deferred.

Delivered (details in [ARCHITECTURE.md §13](ARCHITECTURE.md#13-what-phase-4-implements) and [MARKET_DATA.md](MARKET_DATA.md)):

1. Migration `0003`: `securities`, `market_prices` (one row per security, date and source), `corporate_actions`, `portfolios`, `portfolio_transactions` (unsigned amounts, a per-type check constraint, void instead of edit), and price checks recorded in `validation_results` per security.
2. `MarketDataProvider` protocol, with two sources:
   * a strict **CSV import** that rejects a malformed file whole, with every problem and its line number, and labels its prices user-provided;
   * a **Tiingo** adapter that needs `MARKET_DATA_PROVIDER=tiingo` and the owner's own `TIINGO_API_KEY`. The key never appears in logs or the database. The adapter retries, parses decimals exactly and refuses non-U.S. listings rather than guess a currency.
3. Run-tracked imports and refreshes, with price checks (row exclusion, large moves, gaps, staleness) and a CLI: `python -m app.cli prices import-csv | refresh | status`.
4. Portfolio accounting ([FINANCIAL_METHODOLOGY.md §4](FINANCIAL_METHODOLOGY.md#4-portfolio-accounting)): ledger replay, FIFO and average cost, splits, dividends and fees, realized and unrealized P&L, stale and unpriced positions, daily chain-linked TWR, XIRR (periods of at least 30 days), and a benchmark ETF on adjusted close. Hand-computed tests are in `backend/tests/unit/test_portfolio_accounting.py`.
5. API ([API_CONTRACTS.md §5](API_CONTRACTS.md#5-phase-4-endpoints-market-data-and-portfolios-implemented)): securities, price history, CSV import, portfolio CRUD, transactions with void, holdings and performance. All are refused with 403 outside development and test, and browser writes are allowed only there.
6. UI: the Portfolios module has these parts.
   * The list and create form.
   * Stored-price coverage and the CSV import.
   * The portfolio page: summary, warnings, holdings with price source and staleness, and a two-series performance chart (validated palette, dashed benchmark, legend, end labels, keyboard tooltip, table view).
   * The ledger, where you add and void transactions.
   * Settings, where delete needs the typed name.

   Data Sources shows price counts.
7. Tests: unit tests for the CSV parser, validation, the Tiingo adapter (fake transport) and accounting. Integration tests for the price pipeline and schema, API tests including local-only gating and CORS, and Vitest for the portfolio screens. A seeded Playwright flow creates a portfolio in the browser and checks it against hand-computed values over SYNTHETIC prices.

**Deviations:** authentication was deferred by the owner. Portfolios are gated to local environments instead, and the table has no `owner_id` ([DATA_DICTIONARY.md](DATA_DICTIONARY.md#portfolios--implemented-phase-4)). There is no `yfinance_dev` adapter, and gaps are counted in weekdays because there is no exchange calendar yet.

**Exit criteria:** the ledger, holdings and returns match hand-computed values in the API and in the browser. **Met for SYNTHETIC prices** (`backend/tests/unit/test_portfolio_accounting.py`, `frontend/e2e/portfolios.seeded.spec.ts`). A **live Tiingo refresh** checked against Tiingo's own closes is **not met yet**: no key is configured and `api.tiingo.com` is blocked in the development environment (open decision 3). Accounts are required before any shared deployment (open decision 5).

## Phase 5 — Risk analytics — built, local only; live FRED pending
**Goal:** historical volatility, drawdown, beta, correlation, Sharpe ratio, concentration and downside for securities and portfolios, each traceable to its prices, benchmark and risk-free rate.

Owner decision for this phase (2026-12-14): the risk-free rate comes from a **CSV import plus a FRED adapter** that stays off until `FRED_API_KEY` is set; Sharpe and beta say they are unavailable until stored rates cover the window.

Delivered (details in [ARCHITECTURE.md §14](ARCHITECTURE.md#14-what-phase-5-implements) and [MARKET_DATA.md §7](MARKET_DATA.md#7-reference-rates)):

1. Migration `0004`: `reference_rate_observations` (one row per series, date and source), the run types `rate_import`/`rate_refresh`, and the `rate_csv_import` and `fred` sources.
2. `RateProvider` protocol with two sources: a strict **CSV import** (a FRED download imports as is; blanks and `.` are missing values, never zero) labelled user-provided, and a **FRED** adapter that needs the owner's own key, sends it only as FRED's query parameter and redacts it from logs.
3. Run-tracked imports and refreshes with rate checks (implausible values, large changes, gaps, staleness) and a CLI: `python -m app.cli rates import-csv | refresh | status`.
4. Risk calculators ([FINANCIAL_METHODOLOGY.md §5](FINANCIAL_METHODOLOGY.md#5-risk-analytics)): annualized volatility, maximum drawdown with dates, Sharpe ratio and beta on excess returns, pairwise correlation, worst day, worst 21 days and 5% quantile, HHI concentration by holding and by SIC division. At least 60 observations, or the measure is unavailable with its reason. Hand-computed tests are in `backend/tests/unit/test_risk_calculators.py`.
5. API ([API_CONTRACTS.md §6](API_CONTRACTS.md#6-phase-5-endpoints-risk-analytics-and-reference-rates-implemented)): security risk, portfolio risk, correlation matrix, stored rates and the rate import, all local-only. Every response states its window, benchmark, risk-free source and "Historical measures; not a forecast."
6. UI: the Risk analytics page (security risk, correlation matrix, risk-free rate panel with the CSV import) and a Risk panel on each portfolio page. Data Sources shows rate counts.
7. Tests: unit tests for the rate parser, rate checks, the FRED adapter (fake transport, log redaction) and the calculators; integration tests for the rate pipeline and schema; API tests on closed-form synthetic series, including missing rates, currency mismatch and local-only gating; Vitest for the risk screens; seeded Playwright flows for a security, a correlation matrix and a portfolio.

**Deviations:** the window counts stored daily returns (no exchange calendar); FRED is optional, as decided.

**Exit criteria:** risk measures match hand-computed values in the API and the browser shows exactly the API's values, saying why a measure is unavailable. **Met for SYNTHETIC prices and rates** (`backend/tests/unit/test_risk_calculators.py`, `backend/tests/api/test_risk.py`, `frontend/e2e/risk.seeded.spec.ts`). A **live FRED refresh** checked against FRED's own DTB3 values is **not met yet**: no key is configured and `api.stlouisfed.org` is not reachable from the development environment (open decision 4).

## Phase 6 — Forecasting — built, local only
**Goal:** revenue, earnings and return forecasts that are evaluated honestly: walk-forward on point-in-time data, always against naive baselines, saying so when they do not beat them.

Owner decisions for this phase (2026-12-14): models in **pure Python, with no new dependencies**; forecasting is **local only**, like risk; `legacy/` is **removed after the write-up**.

Delivered (details in [ARCHITECTURE.md §15](ARCHITECTURE.md#15-what-phase-6-implements) and [FORECASTING.md](FORECASTING.md)):

1. Walk-forward framework (`backend/app/forecasting/evaluation.py`): expanding window, no shuffling, every forecaster at the same origins and steps; MAE, RMSE, bias, MASE and MAPE (MAPE withheld when actuals approach zero); empirical intervals from backtest errors; a verdict of `beats_baselines`, `does_not_beat_baseline` or `not_enough_evaluation`.
2. Quarterly revenue and net income: seasonal naive and drift baselines; additive Holt-Winters (ETS) and ridge regression on seasonal lags. The data is point in time: only facts filed by the as-of date, and backtest origins replay each quarter as first filed.
3. Returns: H-day log returns with zero-return and historical-mean baselines, and ridge regression on momentum features.
4. Scenarios and sensitivity: bull and bear growth shifts stored with the run, and a sensitivity table computed on read.
5. Accuracy tracking: stored runs gain realized values as filings and prices arrive; `/forecasts/accuracy` summarizes errors by target, series and role.
6. Storage and API: migration `0005` (`forecast_runs`, `forecast_points`, `forecast_evaluations`); six local-only endpoints ([API_CONTRACTS.md §7](API_CONTRACTS.md#7-phase-6-endpoints-forecasting-implemented)).
7. UI: the Forecasting page, with a form to create a run, a run list, a verdict in words, a chart with interval band, baseline and table view, the backtest, sensitivity and realized tables, inputs, limitations, and deletion with a named confirmation.
8. Tests: hand-computed unit tests for every model and metric; API tests on the SYNTHETIC seasonal company (including the as-of cutoff and a restatement) and on synthetic random-walk and regime prices; Vitest for the screens; seeded Playwright flows for a revenue run and a return run.
9. The legacy comparison ([FORECASTING.md §5](FORECASTING.md#5-compared-with-the-legacy-method)), run offline on SYNTHETIC prices. After it, `legacy/` was removed.

**Deviations:** no scikit-learn or statsmodels (owner decision); `app/forecasting/` rather than `app/analytics/forecasting/`; no significance test on "beats baseline" (stated on every run).

**Exit criteria:** every forecast is backtested walk-forward and compared with its baselines, and the UI says when it does not beat them. **Met for SYNTHETIC filings and prices** (`backend/tests/unit/test_forecasting_core.py`, `backend/tests/api/test_forecasting.py`, `frontend/e2e/forecasting.seeded.spec.ts`). On the fixture company, Holt-Winters does **not** beat the drift baseline, and the page says so. No forecast has yet been made on real filings or prices, because no live SEC, Tiingo or FRED run has been performed (open decisions 1–4).

## Phase 7 — Reporting — built
**Goal:** CSV, Excel and PDF exports of every analysis, whose values match the app and which carry their sources, methodology and limitations.

Owner decisions for this phase (2026-12-15): **openpyxl and ReportLab** for Excel and PDF; **allow the owner's own CSV data** in exports, withholding raw values only from licensed providers that forbid redistribution; **store each file in the database** with its parameters and SHA-256, generated synchronously; **split access by data**: company and comparison reports everywhere, portfolio, risk and forecast reports and the history local only.

Delivered (details in [ARCHITECTURE.md §16](ARCHITECTURE.md#16-what-phase-7-implements) and [REPORTS.md](REPORTS.md)):

1. A format-neutral report document built from the same service calls as the API, for six types: company summary, comparison, portfolio, security risk, portfolio risk and forecast.
2. Renderers: long-format CSV with unrounded values, an Excel workbook with typed and formatted cells, and a landscape PDF. All three carry the same Report, Sources, Methodology and Limitations appendix.
3. Export gating from each source's `redistribution_allowed` and `user_provided` settings: raw Tiingo and FRED values are withheld with a note; SEC data and the owner's CSV imports are included; derived figures are always included with attribution.
4. Formula and markup injection protection; reproducible PDF bytes.
5. Storage and API: migration `0006` (`generated_reports`, with database checks of size and SHA-256 against the bytes); six endpoints ([API_CONTRACTS.md §8](API_CONTRACTS.md#8-phase-7-endpoints-reports-implemented)).
6. UI: the Reports page (create, history, download, delete) and Export controls on the company, comparison, portfolio, risk and forecast views.
7. Tests: API reconciliation of every type against its endpoint, renderer unit tests, Vitest for the screens, and a seeded Playwright flow that checks downloaded files against the API and their stored checksums.

**Deviations:** `POST /reports` returns the finished report (`201`) instead of a job id (`202`); files are stored in the database instead of on disk.

**Exit criteria:** exported values reconcile with the API, every report carries its sources, methodology and limitations, and raw values that may not be redistributed are left out. **Met for SYNTHETIC filings, prices, rates and forecast runs** (`backend/tests/api/test_reports.py`, `frontend/e2e/reports.seeded.spec.ts`). No report has been generated from live SEC, Tiingo or FRED data (open decisions 1–4). A shared deployment needs rate limiting and retention for report creation (Phase 8).

## Phase 8 — Production readiness — built; real domain and live SEC demo pending
**Goal:** a deployment anyone can visit, that shows only what is safe to show, with a clearly labelled demo, measured performance and a written security review.

Owner decisions for this phase (2026-12-15): **no login; public data only** on a shared deployment; hosting on **a single VPS with Docker Compose and Caddy**; demo content is **real SEC companies ingested by the operator plus a synthetic demo portfolio**.

Delivered (details in [ARCHITECTURE.md §17](ARCHITECTURE.md#17-what-phase-8-implements), [DEPLOYMENT.md](DEPLOYMENT.md), [SECURITY.md](SECURITY.md) and [PERFORMANCE.md](PERFORMANCE.md)):

1. Public access split by data: with `FINSIGHT_ENV=production`, SEC data, comparisons, data sources and **demo portfolios** (read-only: holdings, ledger, performance, risk, reports) are served to anyone. Everything else is refused with 403 `local-only-feature`, including any non-demo portfolio id. Every API operation is classified in `backend/tests/api/test_public_access.py`, so a new endpoint cannot be exposed by accident.
2. Demo environment: migration `0007` registers the `demo_synthetic` price source. `python -m app.cli demo seed | status | remove` creates four invented `DEMO-*` securities with deterministic synthetic prices (a fixed seed, run-tracked through the price pipeline) and a demo portfolio, labelled `(SYNTHETIC)` and "Synthetic, not market data" everywhere. It refuses to overwrite anything it did not create. `deploy/seed-demo.sh` ingests real SEC companies first, and refuses (exit 3) without `SEC_USER_AGENT`.
3. Abuse controls on shared deployments: per-client request limits (429 with `Retry-After`), an hourly report-creation limit, report retention (`REPORT_RETENTION_DAYS`, and `python -m app.cli reports prune`), 64 KiB request bodies, strict security headers and CSP, no Swagger UI. Client addresses are taken from `X-Forwarded-For` only when the request comes from Caddy.
4. Performance on a scaled synthetic dataset (`backend/tests/perf/scaled.py`). Batched queries for price coverage, holdings, risk sectors and SEC raw-fact inserts: holdings 735 → 53 ms (125 → 6 queries), portfolio risk 193 → 14 queries, a 142k-fact SEC ingestion 64 → 28 s. EXPLAIN plans showed no missing index. JSON responses carry ETags, and `If-None-Match` returns 304.
5. Deployment (`deploy/`): Compose with Caddy (automatic HTTPS, one origin for web and API), the API, the web app, a one-shot migration, PostgreSQL and a daily `pg_dump` backup service; a tested restore procedure; and `smoke-test.sh`, which checks a deployment from outside.
6. Security review: a STRIDE threat model with trust boundaries and residual risks, dependency audits (pip-audit, npm audit) and shellcheck in CI, and Dependabot.
7. UI: read-only demo portfolios with the demo notice, raw-price withholding notes, the synthetic source badge, a same-origin API label. Screenshots of synthetic data are in the README.
8. CI: an `audit` job, and a `deploy` job that builds the production stack, seeds the demo, runs the smoke test and checks a backup.

**Deviations:** authentication stays deferred by the owner's decision. Private features remain local-only instead of being protected by accounts, which resolves open decision 5 for now. Rate limits are counted in memory in the single API process; no Redis was added.

**Exit criteria:** the production stack starts from a clean checkout, the smoke test passes, the demo is labelled synthetic and read-only, and the endpoint audit classifies every operation. **Met locally** on `localhost` with Caddy's internal certificate authority (the `deploy` CI job repeats it). **Not met yet:** a deployment on a real domain with a publicly trusted certificate, and the demo's real SEC companies, which need open decisions 1 and 2.

---

## Decisions made

| Decision | Outcome | When |
|---|---|---|
| Licence | **GPL-3.0 retained** | Phase 1 |
| Project visibility | **Public portfolio project** | Phase 1 |
| Initial data source | **SEC EDGAR** | Phase 1 |
| Market data | **No paid provider for now**; nothing may assume market prices are available | Phase 1 |
| Price sources | **CSV import of user-provided prices, plus a Tiingo adapter** off until the owner adds a key | Phase 4 |
| Portfolio access | **Single owner, local only**; accounts deferred | Phase 4 |
| Forecasting stack and access | **Pure Python, no new dependencies; local only** | Phase 6 |
| Fate of `legacy/` | **Removed** after the Phase 6 comparison ([FORECASTING.md §5](FORECASTING.md#5-compared-with-the-legacy-method)); git history and [PROJECT_AUDIT.md](PROJECT_AUDIT.md) keep the record | Phase 6 |
| Report libraries, gating, storage and access | **openpyxl and ReportLab; the owner's CSV data may be exported, Tiingo and FRED raw values are withheld; files stored in the database; company and comparison reports everywhere, the rest local only** ([REPORTS.md](REPORTS.md)) | Phase 7 |
| Shared-deployment access | **No login; public data only**: SEC data and read-only demo portfolios are public, everything else local-only ([DEPLOYMENT.md §1](DEPLOYMENT.md#1-what-a-shared-deployment-serves)) | Phase 8 |
| Hosting | **A single VPS with Docker Compose and Caddy**; web and API on one origin, so `NEXT_PUBLIC_API_BASE_URL` is empty ([DEPLOYMENT.md](DEPLOYMENT.md)) | Phase 8 |
| Demo data | **Real SEC companies ingested by the operator, plus a synthetic demo portfolio** of invented `DEMO-*` securities | Phase 8 |

## Open decisions

| # | Decision | Needed by | Recommendation |
|---|---|---|---|
| 1 | **`SEC_USER_AGENT` contact email** (blocks live Phase 2 verification; FinSight will not invent one) | Phase 2 exit | A dedicated project address you control, not a personal one |
| 2 | **Cloud session network access** to `data.sec.gov` and `www.sec.gov` (still blocked) | Phase 2 exit | Add both hosts to the environment allowlist, or run the live checklist from a machine that can reach them. CI does not need them. |
| 3 | **Live Tiingo verification**: an owner key, and network access to `api.tiingo.com` | Phase 4 exit | Create a key in your own Tiingo account, set it in `.env`, refresh one ETF and compare a few closes with Tiingo's site ([MARKET_DATA.md §3](MARKET_DATA.md#3-tiingo)). A public demo must not show Tiingo prices without a redistribution licence. |
| 4 | **Live FRED verification**: an owner key, and network access to `api.stlouisfed.org` | Phase 5 exit | Request a free key in your own FRED account, set `FRED_API_KEY` in `.env`, refresh DTB3 for a recent month and compare a few values with the FRED series page ([MARKET_DATA.md §7.2](MARKET_DATA.md#72-fred)) |
| 5 | **Authentication** approach (deferred from Phase 4) | Before private portfolios are served on a shared deployment. Phase 8 ships without it: shared deployments serve public data and demo portfolios only | Server-side sessions with per-user portfolio ownership (`owner_id` checked on every query) |
| 6 | **Domain name** for the shared deployment (Hosting was decided in Phase 8) | First public deployment | Point a DNS name at the server, set `FINSIGHT_DOMAIN` and run the smoke test ([DEPLOYMENT.md §8](DEPLOYMENT.md#8-checking-a-deployment)) |
