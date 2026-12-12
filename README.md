# FinSight

**FinSight** is a financial analytics and investment-intelligence platform under development. It turns public company filings and market data into explainable financial analysis: statements, ratios, comparisons, portfolio performance, risk and forecasts. Every number can be traced to its source and formula.

> **Status: Phase 3 built (company statements, ratios and comparisons) on the Phase 2 SEC pipeline; no live SEC run performed yet.** The pipeline ingests SEC EDGAR submissions and XBRL company facts, keeps the raw facts exactly as published, normalizes them with lineage, and validates them. The API and web app show what has been ingested, and compute statements, ratios and comparisons from it. Both phases have been tested **only against synthetic, clearly labelled SEC-format fixtures**: no live SEC request has been made, because a contact address for the SEC User-Agent has not been configured and the development environment blocks SEC hosts. A fresh install contains no company data until an operator runs the ingestion CLI ([SEC ingestion](docs/SEC_INGESTION.md)). This repository started as a single-script "Stock Price Predictor" (2024). That script is preserved in [`legacy/`](legacy/), and the audit explains why it is being replaced rather than extended.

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
* **Web app** (Next.js, TypeScript, Tailwind): navigation for all nine planned areas; an Overview that separates infrastructure health from data availability; live Data Sources and Settings pages; and plain statements of what each unbuilt module will do and when.
* **SEC pipeline (Phase 2):** a fair-access EDGAR client (User-Agent required, ≤5 requests/s, retries with backoff, SEC hosts only); a company registry keyed on CIK with ticker and name history; raw source documents and facts stored unaltered with SHA-256 hashes; normalization of 27 metrics (53 concept mappings) through a versioned concept-mapping registry; fiscal period classification, derived quarters, and an amendment policy; validation statuses (`valid`, `warning`, `invalid`; unmapped and unavailable concepts reported, never dropped); idempotent, incremental runs. The CLI is `python -m app.cli sec …`.
* **Company data in the API and web app:** company directory and profile, filings, normalized facts with a source view that traces each value to the raw SEC facts and filings, data-quality reports, and source and pipeline monitoring built from real run records only.
* **Company analytics (Phase 3):** annual, quarterly and trailing-twelve-months statements; seventeen ratios (profitability, liquidity, leverage, efficiency, growth, cash flow) calculated with exact decimals, each with its formula, a reason when it cannot be calculated, and the inputs and SEC facts behind it; a "How is this calculated?" popover and trend charts; comparisons of two to six companies with fiscal-period alignment warnings. The Overview lists only ingested companies.
* **Quality gates:** typed API client generated from the OpenAPI document, with CI failing on contract drift; pytest against a real PostgreSQL; Vitest; Playwright against the full Docker stack, including a database-outage check, and a seeded flow (search → company → statements → popover → comparison) over the synthetic fixtures.

## Modules

| Module | Phase | Status |
|---|---|---|
| Foundation: API, database, web shell, CI | 1 | Done |
| SEC financial data pipeline and data-quality monitoring | 2 | Built; verified offline with synthetic fixtures; live SEC verification pending |
| Company analysis: statements, ratios, trends, comparisons | 3 | Built; verified with synthetic fixtures; check against real filings pending |
| Portfolios: transaction ledger, cost basis, TWR/XIRR, benchmarks | 4 | Planned |
| Risk analytics: volatility, drawdown, beta, correlation, Sharpe, concentration | 5 | Planned |
| Forecasting and scenario analysis | 6 | Planned |
| Reports and exports: CSV, Excel, PDF | 7 | Planned |

## Stack

In use: Python 3.12 · FastAPI · Pydantic · SQLAlchemy 2 · Alembic · PostgreSQL 16 · uv · Ruff · mypy | Next.js · React · TypeScript · Tailwind CSS · TanStack Query · openapi-typescript | pytest · Vitest · Testing Library · Playwright · GitHub Actions · Docker Compose

Added in later phases: scikit-learn (Phase 6). Phase 3 computes ratios with exact decimals and draws its trend chart as plain SVG, so neither pandas nor Recharts was needed ([ARCHITECTURE.md §12.3](docs/ARCHITECTURE.md#123-deviations-from-the-phase-0-plan)).

## Documentation

| Document | Contents |
|---|---|
| [Project audit](docs/PROJECT_AUDIT.md) | What the original repository contained, what was verified by running it, and its defects |
| [Architecture](docs/ARCHITECTURE.md) | System design, layer rules, technology decisions, security baseline, coding conventions |
| [Data dictionary](docs/DATA_DICTIONARY.md) | Implemented provenance and SEC pipeline tables, and the proposed schema for later phases |
| [SEC ingestion](docs/SEC_INGESTION.md) | Configuring and running the SEC pipeline, what a run does, normalization and validation rules, live verification checklist |
| [Data sources](docs/DATA_SOURCES.md) | SEC EDGAR (chosen), market-data evaluation for later, licensing, integrity checks |
| [Financial methodology](docs/FINANCIAL_METHODOLOGY.md) | Formulas and edge-case rules for every metric, portfolio, risk and forecast calculation |
| [API contracts](docs/API_CONTRACTS.md) | v1 conventions, implemented endpoints and planned ones |
| [Roadmap](docs/ROADMAP.md) | Phases, exit criteria, open decisions |
| [Development setup](docs/DEVELOPMENT_SETUP.md) | Running the stack, backend and frontend workflows, tests, CI |

## The legacy predictor

[`legacy/stock_price_predictor.py`](legacy/stock_price_predictor.py) is the original Random Forest script, moved from the oddly named `.python` file with its content unchanged. It downloads Yahoo Finance prices and reports an MAE. The [audit](docs/PROJECT_AUDIT.md#5-defects-in-the-prediction-model) shows its evaluation is invalid, because it shuffles overlapping time windows into train and test sets. Tested chronologically on synthetic random walks, it is roughly 2–5× worse than simply predicting "tomorrow equals today". Reproduce the findings offline:

```bash
python -I legacy/audit/reproduce_findings.py
```

(Install `legacy/requirements.txt` first; see [development setup](docs/DEVELOPMENT_SETUP.md).)

## Disclaimer

FinSight is an analytical and educational project, not investment advice. Historical metrics and forecasts are estimates with stated assumptions and limitations.

## License

GPL-3.0 (see [LICENSE](LICENSE)). Market and financial data are subject to their providers' terms, independent of the code license. See [Data sources](docs/DATA_SOURCES.md).
