# Development Setup

Status: **Phase 1 (foundation)**. Every command on this page was run on a clean checkout of the `claude/finsight-phase-1-foundation` branch before the phase was closed.

What runs today:

* A FastAPI service with health, metric-definition, data-source and pipeline endpoints.
* PostgreSQL 16 with Alembic migrations.
* A Next.js web app that shows the application's status.

**No financial data is collected yet.** SEC ingestion is Phase 2.

## 1. Quick start (Docker)

Prerequisites: Docker with Compose v2 (v2.20 or later, for `--wait`).

```bash
git clone https://github.com/jgabrielritter/Stock-Price-Predictor.git
```

```bash
cd Stock-Price-Predictor
```

```bash
docker compose up --build
```

No `.env` file is needed: every Compose variable has a local-only default. Compose starts four services, in this order:

| Service | What it does | Ready when |
|---|---|---|
| `db` | PostgreSQL 16, data in the named volume `finsight_pgdata` | `pg_isready` succeeds |
| `migrate` | Runs `alembic upgrade head` once, then exits | Exits with code 0 |
| `api` | FastAPI on <http://localhost:8000>; interactive docs at <http://localhost:8000/api/v1/docs> | `GET /api/v1/health` returns 200 |
| `web` | Next.js on <http://localhost:3000> | `GET /` returns 200 |

`api` waits for `db` to be healthy and for `migrate` to complete successfully, so it never serves an unmigrated schema. `web` waits for a healthy `api`. Published ports are bound to `127.0.0.1` only.

Check it:

```bash
curl -s http://localhost:8000/api/v1/health/database
```

The response should have `"status": "healthy"`.

The Overview page should show API *Online*, Database *Healthy* and Financial data *None ingested yet*. Configuration shows *1 setting missing* (`SEC_USER_AGENT`). This is expected: no SEC contact has been provided, and FinSight does not invent one.

Stop the stack and delete the database volume:

```bash
docker compose down --volumes
```

### Overriding defaults

To override, copy the template and edit it:

```bash
cp .env.example .env
```

| Variable | Default | Used by |
|---|---|---|
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | `finsight` / `change-me-local-only` / `finsight` | `db`, and the `DATABASE_URL` Compose builds for `migrate` and `api` |
| `POSTGRES_HOST_PORT`, `API_HOST_PORT`, `WEB_HOST_PORT` | `5432`, `8000`, `3000` | Host ports |
| `FINSIGHT_ENV` | `development` | API (`development`, `test` or `production`) |
| `LOG_LEVEL` | `INFO` | API |
| `CORS_ORIGINS` | `http://localhost:3000` | API. A comma-separated allow-list; `*` is rejected. |
| `NEXT_PUBLIC_API_BASE_URL` | `http://localhost:8000` | Web. The API **origin**: the generated client already prefixes paths with `/api/v1`. It is baked into the browser bundle **at build time**, so rebuild `web` after changing it. |
| `SEC_USER_AGENT` | empty | API, which only validates and reports it in Phase 1. It must name the application and a contact email you control, e.g. `FinSight/0.1 (you@your-own-domain)`. Missing values, values without an email, and placeholder domains (`example.com` etc.) are reported as configuration issues. |
| `SEC_MAX_REQUESTS_PER_SECOND` | `5` | API (Phase 2 SEC client) |

If you change `WEB_HOST_PORT`, add the new origin to `CORS_ORIGINS`. Variables marked "Phase 4" or "Phase 5" in `.env.example` are not read by any code yet.

## 2. Working on the backend

Prerequisites: Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
cd backend
```

```bash
uv sync
```

Start only the database from Compose, then migrate and run the API with reload. The backend reads the repository-root `.env`, where `DATABASE_URL` points at `localhost:5432`.

```bash
docker compose up -d db
```

```bash
uv run alembic upgrade head
```

```bash
uv run uvicorn --factory app.main:create_app --reload
```

The API also starts without `DATABASE_URL`. In that case `/api/v1/health` reports the missing setting and `/api/v1/health/database` returns 503 `not_configured`.

### Checks (the same commands CI runs)

```bash
uv run ruff check .
```

```bash
uv run ruff format --check .
```

```bash
uv run mypy .
```

```bash
uv run alembic check
```

`alembic check` fails if the SQLAlchemy models and the migrations disagree.

### Tests

Database tests need a PostgreSQL database that the suite may migrate and truncate. Never point it at a database you care about. One test also creates and drops a scratch database, so the role needs `CREATEDB`; the Compose `postgres` user has it.

```bash
docker compose exec db createdb -U finsight finsight_test
```

```bash
TEST_DATABASE_URL=postgresql+psycopg://finsight:change-me-local-only@localhost:5432/finsight_test uv run pytest
```

Without `TEST_DATABASE_URL`, database tests are **skipped** and pytest lists them as skipped. CI sets `FINSIGHT_REQUIRE_DB_TESTS=1`, which turns a missing database into a failure, so they can never be skipped silently there.

### Migrations

Create a new revision from model changes, then review the generated file by hand:

```bash
uv run alembic revision --autogenerate -m "short description"
```

Revision files are named `YYYYMMDD_<rev>_<slug>.py`. Migrations are never edited after merge.

## 3. Working on the frontend

Prerequisites: Node.js 22 LTS.

```bash
cd frontend
```

```bash
npm ci
```

```bash
npm run dev
```

The dev server runs on <http://localhost:3000> and expects the API on `http://localhost:8000` unless `NEXT_PUBLIC_API_BASE_URL` is set (in `frontend/.env.local`, or in the environment).

| Command | Purpose |
|---|---|
| `npm run lint` | ESLint (Next.js config) |
| `npm run typecheck` | `tsc --noEmit`, strict |
| `npm test` | Vitest and Testing Library; the API is stubbed, no network |
| `npm run build` | Production build (`output: "standalone"`, used by the Docker image) |
| `npm run test:e2e` | Playwright against a running stack (see below) |

### End-to-end tests

Playwright drives the real stack: browser, Next.js, API and PostgreSQL. Nothing is mocked and no financial-data provider is contacted. Start the stack first:

```bash
docker compose up --build --detach --wait
```

```bash
npx playwright install chromium
```

```bash
npx playwright test --trace off
```

Set `E2E_BASE_URL` to test a stack on another address. The `mobile` project emulates a Pixel 7 and checks that pages do not scroll sideways.

## 4. API contract and generated types

`frontend/lib/api/openapi.json` and `frontend/lib/api/schema.d.ts` are generated from the FastAPI app. Do not edit them by hand. After changing any endpoint or schema, run this from the repository root (it needs `uv` and the frontend's `node_modules`):

```bash
./scripts/generate-api-types.sh
```

Commit the result. CI regenerates both files and fails if they differ from what is committed.

## 5. Continuous integration

`.github/workflows/ci.yml` runs on pushes to `main` and `claude/**`, and on every pull request:

| Job | Steps |
|---|---|
| Backend | `uv sync --frozen`, ruff, ruff format check, mypy strict, `alembic upgrade head`, `alembic check`, downgrade to base and upgrade again, pytest against a PostgreSQL 16 service with `FINSIGHT_REQUIRE_DB_TESTS=1` |
| Frontend | `npm ci`, ESLint, `tsc`, Vitest, `next build` |
| API contract | Regenerates the OpenAPI document and TypeScript types; fails on any diff |
| Docker Compose + Playwright | `docker compose up --build --wait` with no `.env` (as in a fresh clone); checks that the migration job exited 0; smoke-tests the endpoints; runs Playwright (desktop and mobile); stops the database and checks that `/health/database` returns 503 `unavailable` while `/health` stays 200 |

No job uses secrets or contacts SEC EDGAR, Yahoo Finance or any other data provider.

## 6. Legacy script

The original Random Forest script is kept in `legacy/` until Phase 6. Its audit reproduction runs offline on synthetic prices:

```bash
uv venv .venv-legacy
```

```bash
VIRTUAL_ENV=.venv-legacy uv pip install -r legacy/requirements.txt
```

```bash
.venv-legacy/bin/python -I legacy/audit/reproduce_findings.py
```

Expected output is recorded in [PROJECT_AUDIT.md §4](PROJECT_AUDIT.md#4-verification-performed). The script itself (`legacy/stock_price_predictor.py`) needs Yahoo Finance access, and its MAE is not a valid evaluation ([PROJECT_AUDIT.md §5](PROJECT_AUDIT.md#5-defects-in-the-prediction-model)).

## 7. Known limitations of the Phase 1 setup

* **Documentation links** in the web app point to `docs/` on the `main` branch. They resolve once this branch is merged.
* **`NEXT_PUBLIC_API_BASE_URL` is a build-time value.** One image cannot be pointed at different APIs without a rebuild. This is acceptable for local and single-host use; revisit when a deployment target is chosen (Phase 8).
* **No authentication or rate limiting.** Every Phase 1 endpoint is read-only and returns no user data. Both are required before portfolios exist (Phase 4).
* **Sandboxed environments with TLS interception.** Image builds download packages from PyPI and npm. Behind a proxy that re-signs TLS (as in some cloud development sandboxes), the base images must trust the proxy's CA. Ordinary machines and GitHub Actions need nothing extra.

## 8. External access needed in later phases

| Phase | Host | Purpose | Credential |
|---|---|---|---|
| 2 | `www.sec.gov`, `data.sec.gov` | Tickers, submissions, company facts | None; `SEC_USER_AGENT` contact required |
| 4 | Market-data provider (not chosen; no paid provider for now) | Daily prices | Depends on provider |
| 5 | `api.stlouisfed.org` | Risk-free rate (DTB3) | FRED API key |

In Claude Code cloud sessions these hosts must be on the environment's network allowlist; as of Phase 1 they are blocked. Neither tests nor CI need them.
