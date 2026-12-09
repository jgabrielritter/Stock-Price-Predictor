# FinSight

**FinSight** is a financial analytics and investment-intelligence platform under development. It turns public company filings and market data into explainable financial analysis: statements, ratios, comparisons, portfolio performance, risk and forecasts. Every number can be traced to its source and formula.

> **Status: Phase 0 complete (audit and architecture). No application code exists yet.** This repository started as a single-script "Stock Price Predictor" (2024). That script is preserved in [`legacy/`](legacy/), and the audit explains why it is being replaced rather than extended.

## Why

Most stock-analysis demos show a price chart and a model score. FinSight aims to show the work an analyst actually does, and to be honest about it:

- **Real, attributable data:** SEC EDGAR XBRL filings identified by CIK and accession number. No fabricated or hand-entered figures.
- **Explainable calculations:** every metric has a documented formula, inputs, and a status for when it can't be computed (missing, not meaningful, not applicable). Missing data is never treated as zero.
- **Reproducible analytics:** raw source values are stored separately from normalized values, with lineage and versioned transforms.
- **Valid forecasting:** walk-forward validation against naive baselines, point-in-time data, and explicit scenario assumptions.

## Planned modules

| Module | Phase |
|---|---|
| Foundation: API, database, web shell, CI | 1 |
| SEC financial data pipeline and data-quality monitoring | 2 |
| Company analysis: statements, ratios, trends, comparisons | 3 |
| Portfolios: transaction ledger, cost basis, TWR/XIRR, benchmarks | 4 |
| Risk analytics: volatility, drawdown, beta, correlation, Sharpe, concentration | 5 |
| Forecasting and scenario analysis | 6 |
| Reports and exports: CSV, Excel, PDF | 7 |

## Planned stack

Python · FastAPI · Pydantic · SQLAlchemy · Alembic · PostgreSQL · pandas/NumPy · scikit-learn | Next.js · React · TypeScript · Tailwind CSS · Recharts | pytest · Vitest · Playwright · GitHub Actions · Docker

## Documentation

| Document | Contents |
|---|---|
| [Project audit](docs/PROJECT_AUDIT.md) | What the original repository contained, what was verified by running it, and its defects |
| [Architecture](docs/ARCHITECTURE.md) | System design, layer rules, technology decisions, security baseline, coding conventions |
| [Data dictionary](docs/DATA_DICTIONARY.md) | Proposed relational schema with provenance |
| [Data sources](docs/DATA_SOURCES.md) | SEC EDGAR, market-data provider evaluation, licensing, integrity checks |
| [Financial methodology](docs/FINANCIAL_METHODOLOGY.md) | Formulas and edge-case rules for every metric, portfolio, risk and forecast calculation |
| [API contracts](docs/API_CONTRACTS.md) | v1 conventions and endpoints |
| [Roadmap](docs/ROADMAP.md) | Phases, exit criteria, open decisions |
| [Development setup](docs/DEVELOPMENT_SETUP.md) | How to run what exists today |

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
