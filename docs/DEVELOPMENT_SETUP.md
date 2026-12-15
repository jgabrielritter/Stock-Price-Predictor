# Development Setup

Status: **Phase 4 (market data and portfolios)**. The commands on this page were run in the development environment, except the SEC and Tiingo commands that contact those services, which are marked. For Phase 4: backend and frontend checks, the seeded company and portfolio flows against a local PostgreSQL, and the default Playwright suite against a fresh, migrated database in development mode. The Compose stack was last started for Phase 3 (no `.env`; all services healthy, migrations applied, default Playwright suite and database-outage check passing). The Docker images were built with the development environment's proxy certificate added in scratch copies of the Dockerfiles; the Dockerfiles in the repository are unchanged.

What runs today:

* A FastAPI service with health, metric-definition, data-source and pipeline endpoints.
* PostgreSQL 16 with Alembic migrations.
* A Next.js web app that shows the application's status, ingested companies and pipeline monitoring.
* An SEC EDGAR ingestion CLI (`python -m app.cli sec …`).

**A fresh install contains no financial data.** Data appears only after you configure `SEC_USER_AGENT` and run the ingestion CLI ([§2, SEC ingestion](#sec-ingestion)). The pipeline has so far been tested only with synthetic fixtures; no live SEC ingestion has been performed.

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
| `SEC_USER_AGENT` | empty | SEC client and CLI; the API reports its status. It must name the application and a contact email **you control**, e.g. `FinSight/0.1 (you@your-own-domain)`. Missing values, values without an email, and placeholder domains (`example.com` etc.) are reported as configuration issues, and the CLI refuses to contact the SEC (exit code 3). |
| `SEC_MAX_REQUESTS_PER_SECOND` | `5` | SEC client. At most 10 (SEC fair-access limit). |
| `SEC_REQUEST_TIMEOUT_SECONDS` | `30` | SEC client, per request |
| `SEC_MAX_RETRIES` | `4` | SEC client: retries after 429, 5xx, timeouts and connection errors |
| `SEC_FACTS_MAX_AGE_DAYS` | `7` | Facts older than this are reported stale and re-fetched by `sec ingest` |
| `RATE_LIMIT_PER_MINUTE`, `REPORT_RATE_LIMIT_PER_HOUR`, `REPORT_RETENTION_DAYS` | `300`, `20`, `30` | API, only with `FINSIGHT_ENV=production` (a shared deployment, [DEPLOYMENT.md §6](DEPLOYMENT.md#6-abuse-controls)). `0` switches each off |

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

### SEC ingestion

Full reference: [SEC_INGESTION.md](SEC_INGESTION.md). In short, with the database migrated and `SEC_USER_AGENT` set in `.env`:

```bash
uv run python -m app.cli sec refresh-tickers
```

```bash
uv run python -m app.cli sec ingest --ticker AAPL --cik 789019
```

```bash
uv run python -m app.cli sec status
```

With Docker, run the same commands inside the API container, e.g. `docker compose exec api python -m app.cli sec status`. Exit codes: 0 succeeded, 1 failed, 2 usage error, 3 configuration error (no SEC request made), 4 partial. `reprocess` re-normalizes stored facts and needs no network access or contact address.

These commands contact the SEC. **They have not been run from the development environment used to build Phase 2**, because SEC hosts are blocked there and no contact address has been configured.

### Prices and portfolios

Full reference: [MARKET_DATA.md](MARKET_DATA.md). Portfolios and price imports are served only while `FINSIGHT_ENV` is `development` (the default) or `test`: there is no login yet. Import a CSV of daily prices you supply (no key or network needed):

```bash
uv run python -m app.cli prices import-csv --symbol SPY --currency USD --file ~/prices/spy.csv --security-type etf
```

```bash
uv run python -m app.cli prices status
```

The same import is in the web app under **Portfolios → Prices**. Prices imported this way are labelled user-provided everywhere. Automatic refresh needs `MARKET_DATA_PROVIDER=tiingo` and your own `TIINGO_API_KEY` in `.env`; then `uv run python -m app.cli prices refresh --symbol SPY`. **Tiingo has not been called from the development environment** (no key, and `api.tiingo.com` is blocked there). Exit codes match the SEC CLI.

### Risk-free rates and risk analytics

Full reference: [MARKET_DATA.md §7](MARKET_DATA.md#7-reference-rates) and [FINANCIAL_METHODOLOGY.md §5](FINANCIAL_METHODOLOGY.md#5-risk-analytics). Risk measures use stored prices; Sharpe ratio and beta also need DTB3 rates covering the window, and say they are unavailable until then. Like portfolios, risk and rate endpoints are served only in development or test. Import a rate CSV you supply (a DTB3 download from the FRED website works as is; no key or network needed):

```bash
uv run python -m app.cli rates import-csv --series DTB3 --file ~/rates/DTB3.csv
```

```bash
uv run python -m app.cli rates status
```

The same import is on the **Risk analytics** page. Rates imported this way are labelled user-provided. Automatic refresh needs your own `FRED_API_KEY` in `.env`; then `uv run python -m app.cli rates refresh --series DTB3`. **FRED has not been called from the development environment** (no key, and `api.stlouisfed.org` is not reachable there). Exit codes match the SEC CLI.

### Demo portfolio

The demo shown on shared deployments can be seeded into any database. It creates four invented `DEMO-*` securities with deterministic synthetic prices (source `demo_synthetic`, labelled "not market data") and a demo portfolio, through a tracked price-import run. It needs no network.

```bash
uv run python -m app.cli demo seed
```

```bash
uv run python -m app.cli demo status
```

`demo seed --replace` rebuilds it, and `demo remove` deletes only what the seeder created. The seeder refuses to touch a security or portfolio it did not create.

### Reports retention

On a shared deployment, old reports are deleted as new ones are created. To delete them by hand (any environment):

```bash
uv run python -m app.cli reports prune --older-than-days 30
```

### Performance measurements

`tests/perf/scaled.py` builds a scaled SYNTHETIC dataset (fixture companies cloned under CIKs `98xxxxxxxx`, 60 securities over ten years, a 600-transaction portfolio) in a database you name, and times the slow endpoints with their query counts. Use a throwaway, migrated database: `build` refuses one that already holds companies. [PERFORMANCE.md](PERFORMANCE.md) used `--companies 30`.

```bash
uv run python -m tests.perf.scaled build --database-url postgresql+psycopg://finsight:change-me-local-only@localhost:5432/finsight_perf --companies 30
```

```bash
uv run python -m tests.perf.scaled measure --database-url postgresql+psycopg://finsight:change-me-local-only@localhost:5432/finsight_perf --explain
```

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

Without `TEST_DATABASE_URL`, database tests are **skipped** and pytest lists them as skipped.

The SEC tests use **synthetic** SEC-format documents from `tests/fixtures/sec/` (fictional CIKs `9990000001`–`9990000003`), served by an in-memory HTTP transport. They never reach the network and need no contact address. After changing `generate_fixtures.py`, regenerate the fixtures and commit them:

```bash
uv run python tests/fixtures/sec/generate_fixtures.py
```
 CI sets `FINSIGHT_REQUIRE_DB_TESTS=1`, which turns a missing database into a failure, so they can never be skipped silently there.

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

#### Seeded flows (SYNTHETIC fixtures and prices)

The Phase 3 flow (search → company → statements → metric popover → comparison) needs companies, the Phase 4 flow (prices → portfolio → ledger → holdings and returns → void → delete) needs prices, and the Phase 5 flows (security risk, correlation, portfolio risk and concentration) need longer prices and rates. All run against a separate, throwaway database seeded from the **synthetic** SEC fixtures, **synthetic** price series (`SYNTH-A`, `SYNTH-IDX`, and 130 weekdays of `SYNTH-MKT`, `FXDV`, `FXIN`) and a **synthetic** DTB3 series. The seeder is test code (`backend/tests/e2e_seed.py`). It refuses any database whose name does not end in `_e2e`, and it contacts neither SEC nor a price or rate provider. With a local PostgreSQL (the URL below uses the `.env.example` credentials):

```bash
createdb -h localhost -U finsight finsight_e2e
```

```bash
cd backend && uv run python -m tests.e2e_seed postgresql+psycopg://finsight:change-me-local-only@localhost:5432/finsight_e2e
```

```bash
cd backend && DATABASE_URL=postgresql+psycopg://finsight:change-me-local-only@localhost:5432/finsight_e2e uv run uvicorn --factory app.main:create_app --port 8000
```

Then build and start the frontend against that API (`NEXT_PUBLIC_API_BASE_URL=http://localhost:8000 npm run build && npx next start`), and run:

```bash
E2E_SEEDED=1 npx playwright test --trace off
```

`E2E_SEEDED=1` selects only the seeded specs (`e2e/seeded.spec.ts`, `e2e/portfolios.seeded.spec.ts`, `e2e/risk.seeded.spec.ts`, `e2e/forecasting.seeded.spec.ts`, `e2e/reports.seeded.spec.ts`); without it, they are skipped and the default suite expects an empty database. The portfolio, risk, forecasting and report flows need the API in development or test mode (the default). The report flow deletes every stored report before and after it runs, so use a throwaway database. The Vitest fixtures in `frontend/tests/fixtures/analytics/` are API responses captured from this seeded API by `./scripts/capture-analytics-fixtures.sh` (timestamps pinned); recapture them after changing an analytics response.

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
| Backend | `uv sync --frozen`, ruff, ruff format check, mypy strict, `alembic upgrade head`, `alembic check`, downgrade to base and upgrade again, pytest against a PostgreSQL 16 service with `FINSIGHT_REQUIRE_DB_TESTS=1`; checks that the SEC fixtures match their generator, that the SEC CLI exits 3 without a contact address, and that `sec status` reads the migrated database |
| Frontend | `npm ci`, ESLint, `tsc`, Vitest, `next build` |
| API contract | Regenerates the OpenAPI document and TypeScript types; fails on any diff |
| Docker Compose + Playwright | `docker compose up --build --wait` with no `.env` (as in a fresh clone); checks that the migration job exited 0; smoke-tests the endpoints (including an empty `/companies`, the SEC mapping registry, the report catalog and an empty report history); runs Playwright (desktop and mobile); stops the database and checks that `/health/database` returns 503 `unavailable` while `/health` stays 200 |
| Seeded analytics flow | PostgreSQL service with a `finsight_e2e` database seeded by `tests/e2e_seed.py` from the SYNTHETIC fixtures; API and production frontend started on it; checks that the captured Vitest fixtures still match the API; runs every `*.seeded.spec.ts` (company, portfolio, risk, forecasting and report flows) with `E2E_SEEDED=1` |
| Dependency audit | `pip-audit --strict` on the locked Python packages (`uv export --frozen`), and `npm audit --audit-level=high` on all frontend packages ([SECURITY.md §5](SECURITY.md#5-dependency-audit)) |
| Production stack | shellcheck on `deploy/*.sh` and `scripts/*.sh`; builds and starts `deploy/docker-compose.prod.yml` on `localhost` with Caddy's own CA; validates the Caddyfile; checks that `deploy/seed-demo.sh` exits 3 without `SEC_USER_AGENT` (no SEC request is made), then seeds the SYNTHETIC demo with `--skip-sec`; runs `deploy/smoke-test.sh` through Caddy; checks that a backup was written ([DEPLOYMENT.md §10](DEPLOYMENT.md#10-what-has-been-verified)) |

No job uses secrets or contacts SEC EDGAR, Yahoo Finance or any other data provider. CI passing therefore says nothing about live SEC access. The audit jobs reach only the PyPI and npm advisory services. Dependabot (`.github/dependabot.yml`) opens weekly update pull requests.

## 6. Legacy script

The original Random Forest script and its audit reproduction were removed after Phase 6. Commit `1d02d43` is the last one that contains `legacy/`. [FORECASTING.md §5](FORECASTING.md#5-compared-with-the-legacy-method) explains how to check it out in a separate worktree and rerun the audit and the comparison offline, on synthetic prices. The legacy dependencies stay in that worktree and never enter the backend's environment.

## 7. Known limitations

* **Documentation links** in the web app point to `docs/` on the `main` branch. They resolve once this branch is merged.
* **`NEXT_PUBLIC_API_BASE_URL` is a build-time value.** One image cannot be pointed at different APIs without a rebuild. The production deployment builds it empty, so the web app calls the API on its own origin ([DEPLOYMENT.md](DEPLOYMENT.md)).
* **No authentication.** Portfolios (Phase 4) belong to one implicit owner and are served only in development and test, with browser writes allowed only there ([ARCHITECTURE.md §13.2](ARCHITECTURE.md#132-single-owner-local-only)). A shared deployment serves only public SEC data and read-only demo portfolios, with rate limits ([ARCHITECTURE.md §17](ARCHITECTURE.md#17-what-phase-8-implements)). Accounts are required before private portfolios can be served there.
* **Reports in a shared deployment.** Company, comparison and demo portfolio reports are served everywhere, with an hourly creation limit and retention ([REPORTS.md §8](REPORTS.md#8-known-limitations)).
* **Live Tiingo refresh is unverified.** It is tested only against a fake transport ([MARKET_DATA.md §3](MARKET_DATA.md#3-tiingo)).
* **Live FRED refresh is unverified.** It is tested only against a fake transport ([MARKET_DATA.md §7.2](MARKET_DATA.md#72-fred)).
* **Live SEC ingestion is unverified.** See the checklist in [SEC_INGESTION.md §9](SEC_INGESTION.md#9-live-verification-checklist).
* **No scheduler.** Ingestion runs when someone runs the CLI (or a cron job you set up).
* **Sandboxed environments with TLS interception.** Image builds download packages from PyPI and npm. Behind a proxy that re-signs TLS (as in some cloud development sandboxes), the base images must trust the proxy's CA. Ordinary machines and GitHub Actions need nothing extra.

## 8. External access needed

| Phase | Host | Purpose | Credential |
|---|---|---|---|
| 2 | `www.sec.gov`, `data.sec.gov` | Tickers, submissions, company facts | None; `SEC_USER_AGENT` contact required |
| 4 | `api.tiingo.com` (optional; CSV import needs no network) | Daily prices | Your own `TIINGO_API_KEY` |
| 5 | `api.stlouisfed.org` (optional; CSV import needs no network) | Risk-free rate (DTB3) | Your own `FRED_API_KEY` |
| 8 | The SEC hosts above, from the deployment server (`deploy/seed-demo.sh`); an ACME CA (Let's Encrypt or ZeroSSL) for Caddy's certificate | Demo companies; HTTPS | `SEC_USER_AGENT` contact; none for ACME |

In Claude Code cloud sessions these hosts must be on the environment's network allowlist; as of Phase 8 they are still blocked. Neither tests nor CI need them.
