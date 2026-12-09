# Development Setup

## Current state (Phase 0)

The FinSight application is **not scaffolded yet**: there is no `backend/` or `frontend/`. The only runnable code is the legacy script and its audit reproduction.

### Run the legacy audit reproduction (offline, synthetic data)

Requires Python 3.11+ ([uv](https://docs.astral.sh/uv/) recommended).

```bash
uv venv .venv-legacy
```

```bash
VIRTUAL_ENV=.venv-legacy uv pip install -r legacy/requirements.txt
```

```bash
.venv-legacy/bin/python -I legacy/audit/reproduce_findings.py
```

Expected output is recorded in [PROJECT_AUDIT.md §4](PROJECT_AUDIT.md#4-verification-performed). The script uses **synthetic** prices and needs no network access.

### Run the legacy script itself (needs Yahoo Finance access)

```bash
.venv-legacy/bin/python legacy/stock_price_predictor.py
```

It prompts for ticker, start and end date, then opens a Plotly chart in the browser. Read [PROJECT_AUDIT.md §5](PROJECT_AUDIT.md#5-defects-in-the-prediction-model) first: its MAE and chart are not valid evaluations.

## Planned setup (from Phase 1)

Prerequisites: Docker with Compose v2, Python 3.12+ with `uv`, Node.js 22 LTS.

```bash
cp .env.example .env
```

```bash
docker compose up --build
```

This will start Postgres (5432), the API at `http://localhost:8000` (OpenAPI UI at `/docs`), and the web app at `http://localhost:3000`. Backend-only and frontend-only workflows (`uv run pytest`, `npm run dev`, `npm run test`, `npx playwright test --trace off`) will be documented here as they are added, and each command will be verified on a clean checkout before the phase closes.

## External access needed in later phases

| Phase | Host | Purpose | Credential |
|---|---|---|---|
| 2 | `www.sec.gov`, `data.sec.gov` | Tickers, submissions, company facts | None; `SEC_USER_AGENT` contact required |
| 4 | Chosen price provider (e.g. `api.tiingo.com`) | Daily prices | Provider API key |
| 5 | `api.stlouisfed.org` | Risk-free rate (DTB3) | FRED API key |

In Claude Code cloud sessions these hosts must be on the environment's network allowlist; as of Phase 0 they are blocked.
