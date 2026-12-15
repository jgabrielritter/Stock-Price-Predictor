# Deploying FinSight

How to run a public, shared FinSight instance on one server with Docker Compose and Caddy.
For local development see [DEVELOPMENT_SETUP.md](DEVELOPMENT_SETUP.md); for the security
model see [SECURITY.md](SECURITY.md).

## 1. What a shared deployment serves

FinSight has no login. A shared deployment therefore runs the API with
`FINSIGHT_ENV=production`, and the API serves only data that is safe to show anyone:

| Served to anyone | Refused with 403 `local-only-feature` |
|---|---|
| SEC company data: companies, filings, facts with lineage, statements, metrics, data quality | Creating, changing or deleting portfolios and transactions |
| Comparisons and metric definitions | Price and rate imports, the securities list, price history |
| Data sources, pipeline runs, health | Security risk, correlation, reference rates |
| **Demo portfolios**, read-only: holdings, ledger, performance, risk | Every non-demo portfolio (an unknown id gets the same 403, so ids cannot be probed) |
| Reports on companies, comparisons and demo portfolios | Reports on private portfolios, the report history, forecasting |

Every API operation is classified in `backend/tests/api/test_public_access.py`. A new
endpoint that is neither public nor refused fails that test, so nothing is exposed by
accident. Raw prices whose licence forbids redistribution (Tiingo) are withheld from public
holdings, as they are from exports (docs/REPORTS.md §3). Your own private use of FinSight
stays on your own machine (`FINSIGHT_ENV=development`).

## 2. Requirements

- A Linux server with Docker Engine and the Compose plugin (`docker compose version`), 2 GB of
  memory and a few GB of disk. Everything runs in containers.
- A DNS name whose A/AAAA record points at the server, and inbound ports 80 and 443 open.
  Caddy obtains and renews the HTTPS certificate on its own.
- For company data: outbound HTTPS to `www.sec.gov` and `data.sec.gov`, and an SEC contact
  address you control (§5). Without it the site runs, but shows no company data.

## 3. Layout

`deploy/docker-compose.prod.yml` starts six services:

| Service | Role | Published |
|---|---|---|
| `caddy` | HTTPS, security headers, `/api/*` → `api`, everything else → `web` | 80, 443 |
| `web` | Next.js, built with an empty API base URL so the browser calls `/api/v1/...` on the same origin | no |
| `api` | FastAPI, one uvicorn process, `FINSIGHT_ENV=production` | no |
| `migrate` | `alembic upgrade head`, then exits; `api` starts only after it succeeds | no |
| `db` | PostgreSQL 16, data in the `pgdata` volume | no |
| `backup` | `pg_dump` every 24 hours into `BACKUP_DIR` (§7) | no |

Because the web app and the API share one origin, browsers make no cross-origin requests:
the Phase 7 CORS caveat (cross-origin POSTs refused on shared deployments) does not apply.
`api` and `web` run with read-only root filesystems, no Linux capabilities and
`no-new-privileges`. Container logs are rotated (3 × 10 MB per service).

## 4. Install

On the server, from a clone of the repository:

```bash
cp deploy/.env.example deploy/.env
```

Edit `deploy/.env`: set `FINSIGHT_DOMAIN` and a long random `POSTGRES_PASSWORD`
(`openssl rand -base64 32`). Compose refuses to start without either. Then:

```bash
docker compose --env-file deploy/.env -f deploy/docker-compose.prod.yml up -d --build --wait
```

The first start builds the images, migrates the database and requests the certificate.
`deploy/.env` and `deploy/backups/` are gitignored.

## 5. Demo content

```bash
deploy/seed-demo.sh
```

It runs, inside the `api` container:

1. **SEC EDGAR, real public filings.** `sec refresh-tickers`, then `sec ingest` for the
   tickers in `deploy/demo-companies.txt` (edit the list freely). This needs `SEC_USER_AGENT`
   in `deploy/.env`: your application name and a contact email you control, in the form
   `AppName/version (you@yourdomain)`, as SEC's fair-access policy requires. FinSight never
   invents one. Without it the step stops with a configuration error (exit 3) before any
   request is made, and the demo portfolio is not seeded. Exit 4 means some companies were
   only partly ingested; the run records on the Data sources page say which.
2. **The demo portfolio, synthetic.** `demo seed --replace` generates three years of
   deterministic prices for four invented securities (`DEMO-INDEX`, `DEMO-GROWTH`,
   `DEMO-VALUE`, `DEMO-BOND`) and builds "Demo portfolio (SYNTHETIC)" on them: deposits, buys,
   a dividend and a sale. The prices are stored through the normal run-tracked price pipeline
   under their own data source, `demo_synthetic` ("Synthetic demo prices (not market data)"),
   and every screen and export labels them. They are never attached to a real ticker:
   `demo seed` refuses to run if a `DEMO-*` symbol already has prices from another source.

`deploy/seed-demo.sh --skip-sec` seeds only the demo portfolio. Re-run the script whenever you
like; `--replace` rebuilds the demo with prices up to the last weekday.

Other demo commands, run with
`docker compose --env-file deploy/.env -f deploy/docker-compose.prod.yml exec api python -m app.cli demo ...`:
`demo status`, and `demo remove`, which deletes the demo portfolios, the synthetic prices and
unused `DEMO-*` securities, and nothing else.

No risk-free rate is seeded, so Sharpe ratio and beta show as unavailable with the reason.
To fill them, import a DTB3 file you are entitled to use with `rates import` (docs/MARKET_DATA.md).

## 6. Abuse controls

Set in `deploy/.env`; per client address; `0` switches a limit off.

| Setting | Default | Effect |
|---|---|---|
| `RATE_LIMIT_PER_MINUTE` | 300 | All API requests except health checks. Over the limit: 429 with `Retry-After` |
| `REPORT_RATE_LIMIT_PER_HOUR` | 20 | Report creation, which renders a file and is the most expensive request |
| `REPORT_RETENTION_DAYS` | 30 | Stored reports older than this are deleted when a new report is created |

The limits are counted in memory, which is why the API runs as **one** uvicorn process. Several
processes would each count separately. The client address is the TCP peer, which uvicorn
replaces with the `X-Forwarded-For` client only when the request comes from Caddy's fixed
address (`--forwarded-allow-ips 172.31.250.10`). A client cannot pick its own address by
sending that header. Request bodies are capped at 64 KiB on a shared deployment (413 above
it). To clear old reports by hand:
`... exec api python -m app.cli reports prune --older-than-days 7`.

## 7. Backups and restore

The `backup` service writes `finsight-<UTC timestamp>.dump` (pg_dump custom format) to
`BACKUP_DIR` once a day and deletes dumps older than `BACKUP_KEEP_DAYS` (14). Copy that
directory off the server; a backup on the same disk does not survive the disk.

To restore into a fresh database (tested with a dump of the demo deployment):

```bash
COMPOSE="docker compose --env-file deploy/.env -f deploy/docker-compose.prod.yml"
$COMPOSE stop api web caddy
$COMPOSE exec db sh -c 'dropdb -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
$COMPOSE exec backup sh -c 'pg_restore --no-owner --dbname="$PGDATABASE" /backups/finsight-YYYYMMDDTHHMMSSZ.dump'
$COMPOSE up -d --wait
```

`migrate` runs again on start and applies any newer migrations to the restored data.

## 8. Checking a deployment

```bash
deploy/smoke-test.sh https://your.domain
```

It checks, from outside:

- HTTPS and the security headers;
- that the Swagger UI is not served;
- that public data is served;
- that writes, imports, private portfolio ids and cross-origin write preflights are refused;
- that the demo portfolio is readable.

It creates nothing. CI runs the same script against a local copy of this stack (§10).

## 9. Updating

```bash
git pull
docker compose --env-file deploy/.env -f deploy/docker-compose.prod.yml up -d --build --wait
```

Migrations run automatically before the new API starts. Set `FINSIGHT_BUILD_SHA` to the
deployed commit to show it on the Settings page.

## 10. What has been verified

- **Verified locally, and repeated by CI:** the whole stack built and ran with
  `FINSIGHT_DOMAIN=localhost` and Caddy's own certificate authority. The CI job `deploy` in
  `.github/workflows/ci.yml` repeats these checks on every push; its first GitHub run is the
  first time they run outside the development environment. The checks were:
  - the Caddyfile validates;
  - all services become healthy;
  - `seed-demo.sh` refuses SEC ingestion without `SEC_USER_AGENT`, then seeds the synthetic demo;
  - the smoke test passes;
  - a backup is written.
- **Verified locally:** a dump restored into a fresh database with every row intact, and every
  page loaded in Chromium with no Content-Security-Policy violation.
- **Not verified:** a real domain with a publicly trusted certificate, and live SEC ingestion.
  The development environment has no access to SEC, so `deploy/seed-demo.sh` has only been run
  up to its configuration check. Treat the first real run as the first test of that step, and
  check the Data sources page afterwards.
