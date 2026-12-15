# FinSight

**FinSight** is a financial analytics and investment-intelligence platform under development. It turns public company filings and market data into explainable financial analysis: statements, ratios, comparisons, portfolio performance, risk and forecasts. Every number can be traced to its source and formula.

> **Status: Phase 8 built (a production deployment with Compose and Caddy, a public read-only demo built on synthetic prices, abuse controls, a security review and performance work) on Phase 7 (CSV, Excel and PDF reports that reconcile with the app), Phase 6 (forecasting with walk-forward evaluation and mandatory baselines), Phase 5 (risk analytics), Phase 4 (stored prices and local-only portfolios) and Phases 2–3 (SEC pipeline, company analytics); no live SEC, price-provider or FRED run performed yet.** Portfolios and risk measures work today with prices and risk-free rates you import from CSV files; those are labelled user-provided. Optional Tiingo and FRED adapters stay off until you add your own keys, and have only been tested against fakes. There is no login: a shared deployment serves public SEC data and a clearly labelled demo portfolio built from synthetic `DEMO-*` prices, read only; your own portfolios, risk and forecasts are served only when the app runs locally ([deployment](docs/DEPLOYMENT.md)). Reports export every analysis with its sources, methodology and limitations, and leave out raw values whose licence forbids redistribution ([reports](docs/REPORTS.md)). Every forecast is backtested walk-forward against naive baselines and says plainly when it does not beat them ([forecasting](docs/FORECASTING.md)). The pipeline ingests SEC EDGAR submissions and XBRL company facts, keeps the raw facts exactly as published, normalizes them with lineage, and validates them. The API and web app show what has been ingested, and compute statements, ratios and comparisons from it. Both phases have been tested **only against synthetic, clearly labelled SEC-format fixtures**: no live SEC request has been made, because a contact address for the SEC User-Agent has not been configured and the development environment blocks SEC hosts. A fresh install contains no company data until an operator runs the ingestion CLI ([SEC ingestion](docs/SEC_INGESTION.md)). This repository started as a single-script "Stock Price Predictor" (2024). The audit explains why it was replaced rather than extended. After Phase 6 compared it with the new forecasting on synthetic data, the script was removed; git history keeps it.

## Why

Most stock-analysis demos show a price chart and a model score. FinSight aims to show the work an analyst actually does, and to be honest about it:

- **Real, attributable data:** SEC EDGAR XBRL filings identified by CIK and accession number. No fabricated or hand-entered figures.
- **Explainable calculations:** every metric has a documented formula, inputs, and a status for when it can't be computed (missing, not meaningful, not applicable). Missing data is never treated as zero.
- **Reproducible analytics:** raw source values are stored separately from normalized values, with lineage and versioned transforms.
- **Valid forecasting:** walk-forward validation against naive baselines, point-in-time data, and explicit scenario assumptions.

## Quick start

Requires Docker with Compose v2.

```bash
docker compose up --build
```

Then open <http://localhost:3000> (web app) or <http://localhost:8000/api/v1/docs> (API). No `.env` is needed for local use. Development workflows, tests and configuration are in [Development setup](docs/DEVELOPMENT_SETUP.md).

## What works today

* **API** (FastAPI): health checks that distinguish an unconfigured, unreachable or unmigrated database from a healthy one; financial metric definitions (formulas, inputs, limitations); the data-source registry; and ingestion run history (written only by real ingestion runs). Errors use RFC 9457 problem details.
* **Database** (PostgreSQL 16, Alembic): provenance tables for data sources, ingestion runs and validation results, with constraints that reject inconsistent records.
* **Web app** (Next.js, TypeScript, Tailwind): navigation for all nine planned areas; an Overview that separates infrastructure health from data availability; live Data Sources and Settings pages; and pages for every module, none of which shows data that has not been ingested or imported.
* **SEC pipeline (Phase 2):** a fair-access EDGAR client (User-Agent required, ≤5 requests/s, retries with backoff, SEC hosts only); a company registry keyed on CIK with ticker and name history; raw source documents and facts stored unaltered with SHA-256 hashes; normalization of 27 metrics (53 concept mappings) through a versioned concept-mapping registry; fiscal period classification, derived quarters, and an amendment policy; validation statuses (`valid`, `warning`, `invalid`; unmapped and unavailable concepts reported, never dropped); idempotent, incremental runs. The CLI is `python -m app.cli sec …`.
* **Company data in the API and web app:** company directory and profile, filings, normalized facts with a source view that traces each value to the raw SEC facts and filings, data-quality reports, and source and pipeline monitoring built from real run records only.
* **Company analytics (Phase 3):** annual, quarterly and trailing-twelve-months statements; seventeen ratios (profitability, liquidity, leverage, efficiency, growth, cash flow) calculated with exact decimals, each with its formula, a reason when it cannot be calculated, and the inputs and SEC facts behind it; a "How is this calculated?" popover and trend charts; comparisons of two to six companies with fiscal-period alignment warnings. The Overview lists only ingested companies.
* **Market data and portfolios (Phase 4, local only):** daily prices from a CSV file you supply or from Tiingo with your own key, validated and stored per source. Portfolios are built from a transaction ledger (deposits, buys, sells, dividends, fees, splits, with void instead of edit). They support FIFO or average cost, realized and unrealized gains, and unpriced and stale-price warnings. Returns are time-weighted and money-weighted (XIRR), compared with a benchmark ETF, and shown as a chart and a table. Every figure says which price source it used.
* **Risk analytics (Phase 5, local only):** historical volatility, maximum drawdown, Sharpe ratio, beta, correlation with a benchmark, worst day, worst 21 days and the 5% daily quantile for any priced security or portfolio, a correlation matrix, and concentration by holding and by SIC sector. Sharpe and beta use the 3-month T-bill rate (DTB3) from a CSV you supply or from FRED with your own key; without rates covering the window they say so instead of assuming one. Every result states its window, benchmark and sources, and that it is a historical measure, not a forecast.
* **Forecasting (Phase 6, local only):** quarterly revenue and net income forecasts (seasonal naive, drift, additive Holt-Winters, ridge on seasonal lags) and multi-day log-return forecasts (ridge on momentum against zero-return and historical-mean baselines). Every run is backtested walk-forward on point-in-time data (facts as first filed at each origin), compared with naive baselines on MAE, RMSE, bias and MASE, and says plainly when it does not beat them. Runs store their inputs, assumptions and limitations, show bull and bear scenarios and a sensitivity table, and are scored against actuals once those arrive. Pure Python; no numerical dependencies.
* **Reports (Phase 7):** company summary, comparison, portfolio, security risk, portfolio risk and forecast reports as CSV (unrounded, one value per line), Excel (typed, formatted cells) or PDF. Each is built from the same calculations as its page and carries a Report, Sources, Methodology and Limitations appendix. Raw SEC data and your own CSV imports are exported; raw Tiingo and FRED values are withheld with a note. Files are stored with their parameters and a SHA-256 the database checks against the bytes, and can be downloaded again exactly. Company and comparison reports work everywhere; the rest are local only.
* **Deployment and demo (Phase 8):** a production Compose stack (Caddy with automatic HTTPS, API, web, a one-shot migration job, PostgreSQL and nightly `pg_dump` backups) serving the web app and the API from one origin. Without a login, a shared deployment serves public SEC data and demo portfolios read only, and keeps every other route local. The demo is a portfolio of four invented `DEMO-*` securities with deterministic synthetic prices, stored under their own source and labelled "Synthetic, not market data" wherever they appear. `deploy/seed-demo.sh` can add real SEC companies when you configure a contact address. Shared deployments have per-client rate limits, an hourly limit on report creation, report retention, request size limits, strict security headers and no API docs. Responses carry ETags. Batched queries cut the holdings page from 125 queries to 6 and halved SEC ingestion time ([performance](docs/PERFORMANCE.md)). A STRIDE threat model, dependency audits in CI and Dependabot are described in [security](docs/SECURITY.md).
* **Quality gates:** typed API client generated from the OpenAPI document, with CI failing on contract drift; pytest against a real PostgreSQL; Vitest; Playwright against the full Docker stack, including a database-outage check, and seeded flows over synthetic fixtures and prices (search → company → statements → popover → comparison; prices → portfolio → ledger → returns; revenue and return forecasts; exports checked against the API and their stored checksums); dependency audits; and a CI job that starts the production stack, seeds the demo and runs the deployment smoke test.

## Modules

| Module | Phase | Status |
|---|---|---|
| Foundation: API, database, web shell, CI | 1 | Done |
| SEC financial data pipeline and data-quality monitoring | 2 | Built; verified offline with synthetic fixtures; live SEC verification pending |
| Company analysis: statements, ratios, trends, comparisons | 3 | Built; verified with synthetic fixtures; check against real filings pending |
| Portfolios: transaction ledger, cost basis, TWR/XIRR, benchmarks; CSV and Tiingo prices | 4 | Built, local only (no login yet); verified with synthetic prices; live Tiingo pending |
| Risk analytics: volatility, drawdown, beta, correlation, Sharpe, concentration; CSV and FRED risk-free rates | 5 | Built, local only; verified with synthetic prices and rates; live FRED pending |
| Forecasting: walk-forward backtests, mandatory baselines, scenarios, accuracy tracking | 6 | Built, local only; verified with synthetic filings and prices |
| Reports and exports: CSV, Excel, PDF with sources, methodology and limitations; export gating | 7 | Built; verified with synthetic data; company and comparison reports everywhere, the rest local only |
| Production: deployment, public demo, abuse controls, security review, performance | 8 | Built; production stack verified locally on `localhost` with synthetic data; a real domain and live SEC demo companies pending |

## Screenshots

All screenshots show **synthetic data**: fixture companies whose names end in "(SYNTHETIC)" with invented CIKs, and the demo portfolio of invented `DEMO-*` securities. None of it is real company or market data.

| | |
|---|---|
| ![Demo portfolio with holdings and returns against its benchmark, built from synthetic prices](docs/screenshots/demo-portfolio.png) | ![Company page for a synthetic fixture company with profile, data availability and statements](docs/screenshots/company-synthetic.png) |
| Demo portfolio on a shared deployment (synthetic prices, read only) | Company page (synthetic SEC-format fixture) |
| ![Comparison of two synthetic fixture companies with fiscal-period warnings](docs/screenshots/comparison-synthetic.png) | ![The synthetic demo price source on the Data sources page](docs/screenshots/data-sources.png) |
| Comparison with fiscal-period warnings (synthetic fixtures) | The demo price source, labelled as not market data |

## Stack

In use: Python 3.12 · FastAPI · Pydantic · SQLAlchemy 2 · Alembic · PostgreSQL 16 · uv · Ruff · mypy | Caddy | Next.js · React · TypeScript · Tailwind CSS · TanStack Query · openapi-typescript | pytest · Vitest · Testing Library · Playwright · pip-audit · npm audit · Dependabot · GitHub Actions · Docker Compose

Phases 3–4 compute with exact decimals and draw charts as plain SVG, and Phase 6 fits its models in pure Python, so neither pandas, scikit-learn nor Recharts was needed ([ARCHITECTURE.md §12.3](docs/ARCHITECTURE.md#123-deviations-from-the-phase-0-plan)).

## Documentation

| Document | Contents |
|---|---|
| [Project audit](docs/PROJECT_AUDIT.md) | What the original repository contained, what was verified by running it, and its defects |
| [Architecture](docs/ARCHITECTURE.md) | System design, layer rules, technology decisions, security baseline, coding conventions |
| [Data dictionary](docs/DATA_DICTIONARY.md) | Implemented provenance, SEC, market-data, portfolio, risk, forecasting and report tables |
| [SEC ingestion](docs/SEC_INGESTION.md) | Configuring and running the SEC pipeline, what a run does, normalization and validation rules, live verification checklist |
| [Data sources](docs/DATA_SOURCES.md) | SEC EDGAR, price sources, licensing, integrity checks |
| [Market data](docs/MARKET_DATA.md) | CSV price import, the Tiingo adapter and its setup, price checks, runs and exit codes |
| [Financial methodology](docs/FINANCIAL_METHODOLOGY.md) | Formulas and edge-case rules for every metric, portfolio, risk and forecast calculation |
| [Forecasting](docs/FORECASTING.md) | Models, point-in-time data, walk-forward evaluation and baselines, the comparison with the legacy predictor |
| [Reports](docs/REPORTS.md) | Report types, the CSV, Excel and PDF formats, export gating, storage and checksums, reconciliation tests |
| [API contracts](docs/API_CONTRACTS.md) | v1 conventions and every implemented endpoint |
| [Deployment](docs/DEPLOYMENT.md) | Running a shared deployment on one server: Compose and Caddy, demo content, abuse controls, backups and restore, smoke test |
| [Security](docs/SECURITY.md) | Threat model, trust boundaries, controls, dependency audit, residual risks, reporting a vulnerability |
| [Performance](docs/PERFORMANCE.md) | Measurements on a scaled synthetic dataset, what changed, query plans, HTTP caching |
| [Roadmap](docs/ROADMAP.md) | Phases, exit criteria, open decisions |
| [Development setup](docs/DEVELOPMENT_SETUP.md) | Running the stack, backend and frontend workflows, tests, CI |

## The legacy predictor

The original Random Forest script (`.python`, later `legacy/stock_price_predictor.py`) downloaded Yahoo Finance prices and reported an MAE. The [audit](docs/PROJECT_AUDIT.md#5-defects-in-the-prediction-model) shows its evaluation was invalid, because it shuffled overlapping time windows into train and test sets. Tested chronologically on synthetic random walks it was roughly 2–5× worse than "tomorrow equals today". [FORECASTING.md §5](docs/FORECASTING.md#5-compared-with-the-legacy-method) compares it with FinSight's walk-forward method; the script was then removed. To rerun the comparison, check out commit `1d02d43`, the last commit that contains `legacy/`.

## Disclaimer

FinSight is an analytical and educational project, not investment advice. Historical metrics and forecasts are estimates with stated assumptions and limitations.

## License

GPL-3.0 (see [LICENSE](LICENSE)). Market and financial data are subject to their providers' terms, independent of the code license. See [Data sources](docs/DATA_SOURCES.md).
