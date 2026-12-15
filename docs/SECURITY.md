# Security

The Phase 8 security review covers FinSight's threat model, the controls for each threat,
the dependency audit and the risks that remain. How to run a shared instance is in
[DEPLOYMENT.md](DEPLOYMENT.md).

## 1. Reporting a vulnerability

Report it privately through GitHub: **Security → Report a vulnerability** on the repository,
which opens a private advisory. Please do not open a public issue for a vulnerability.

## 2. What is being protected

| Asset | Where it lives | Why it matters |
|---|---|---|
| The owner's portfolios, transactions and imported prices | PostgreSQL, local instance only | Private financial data |
| Provider credentials (`TIINGO_API_KEY`, `FRED_API_KEY`) and the SEC contact address | Environment only | Abuse would be charged to, or blamed on, the owner |
| Integrity of financial figures | SEC facts, normalized facts, prices | Wrong numbers presented as sourced would mislead |
| Licensed raw data (Tiingo prices, FRED rates) | PostgreSQL | Redistribution is not allowed |
| Availability of a shared instance | One server | Cheap requests must not take it down |

## 3. Trust boundaries

```
 Internet ──HTTPS──▶ Caddy ──▶ web (Next.js)          browser JS calls /api/v1 on the same origin
                         └──▶ api (FastAPI) ──▶ db (PostgreSQL)
 Operator ──docker exec──▶ api CLI ──HTTPS──▶ SEC EDGAR / Tiingo / FRED (fixed URLs)
```

- **Browser → Caddy:** untrusted. Everything a visitor sends is input.
- **Caddy → API:** Caddy's fixed address is the only proxy whose `X-Forwarded-For` the API
  believes.
- **API → database:** trusted, on a private Docker network with no published port.
- **CLI → providers:** the API never fetches a URL taken from a request. Ingestion runs only
  from the operator's command line, against fixed provider URLs.
- **Provider responses → database:** untrusted. Every SEC, price and rate response is
  validated before it is stored, and runs record what failed.

## 4. Threats (STRIDE) and controls

| | Threat | Control | Where |
|---|---|---|---|
| **S**poofing | A visitor acts as the owner and reads or changes private portfolios | There is no login, so a shared deployment does not serve private data at all. Only demo portfolios are readable, and every write is refused | `require_local_features`, `require_local_or_demo_portfolio` (`app/api/deps.py`); audit test `tests/api/test_public_access.py` |
| | A client fakes its address to dodge rate limits | `X-Forwarded-For` is honoured only from Caddy's fixed IP | `--forwarded-allow-ips` in `deploy/docker-compose.prod.yml`; `app/core/rate_limit.py` |
| **T**ampering | Spreadsheet formula or PDF markup injection through company names or notes | Text cells are escaped or typed as strings; PDF text is escaped | docs/REPORTS.md §5; `tests/api/test_reports.py` |
| | SQL injection | All queries are built with SQLAlchemy and bound parameters; no SQL is assembled from strings with input | `app/services/*` |
| | A stored report silently changed | SHA-256 per file, enforced by a database check constraint | migration 0006 |
| | Fixtures or demo prices mistaken for real data | Demo symbols are invented (`DEMO-*`) under their own `demo_synthetic` source, labelled on every screen. Fixtures are named SYNTHETIC and isolated from ingestion | `app/demo/`, migration 0007 |
| **R**epudiation | Unclear who changed what | Single owner; every ingestion is a run record with its parameters; transactions are voided, never deleted; request IDs in logs and problem responses | `ingestion_runs`, `portfolio_transactions` |
| **I**nformation disclosure | Private ids probed on a shared deployment | Unknown and private portfolio ids get the same 403 | `tests/api/test_public_access.py` |
| | Licensed raw values redistributed | Tiingo and FRED raw values are withheld from exports and from public holdings; derived figures are kept, with attribution | `app/reports/policy.py`, `withhold_raw_prices` |
| | Secrets in logs or responses | Keys are `SecretStr`, never logged or stored; FRED keys are redacted from URLs; problem responses carry no stack traces or SQL | `app/core/config.py`, `app/core/errors.py` |
| | Clickjacking, MIME sniffing, referrer leaks | API: `default-src 'none'` CSP, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: no-referrer`. Site: HSTS, a CSP that allows only its own origin, `Permissions-Policy` | `app/main.py`, `deploy/Caddyfile` |
| | Interactive docs loading third-party scripts | Swagger UI is not served in production | `create_app` |
| **D**enial of service | Request floods | 300 requests a minute per client by default; report creation 20 an hour; health checks exempt | `RATE_LIMIT_PER_MINUTE`, `REPORT_RATE_LIMIT_PER_HOUR` |
| | Large bodies | 64 KiB cap on a shared deployment (413 problem response, also for bodies sent without a length), 8 MiB locally | `RequestBodyLimitMiddleware` in `app/main.py`; `tests/api/test_hardening.py` |
| | Disk filled with stored reports | 10 MiB per report; reports older than 30 days are deleted on shared deployments; `reports prune` | `REPORT_RETENTION_DAYS` |
| | Expensive queries | Batched price loading and bounded parameters (see docs/PERFORMANCE.md) | `app/services/market.py` |
| **E**levation of privilege | Container escape or a writable image | `api` and `web` run as uid 10001, with a read-only root filesystem, all capabilities dropped and `no-new-privileges` | `deploy/docker-compose.prod.yml` |
| | Cross-site writes from another origin | Same-origin deployment; CORS allows only GET in production, so cross-origin write preflights fail | `tests/api/test_public_access.py`, `deploy/smoke-test.sh` |
| | The demo flag set over HTTP to expose a portfolio | `is_demo` is not part of any request schema; only the operator CLI sets it | `tests/api/test_public_access.py` |

## 5. Dependency audit

| Check | Result on 2026-12-15 (run locally) | In CI |
|---|---|---|
| `pip-audit --strict` on every locked Python package (`uv export --frozen`) | No known vulnerabilities | `audit` job |
| `npm audit` on all frontend packages, production and development | 0 vulnerabilities | `audit` job, fails on high or critical |
| Shell scripts (`shellcheck`) | No findings | `deploy` job |

Dependabot (`.github/dependabot.yml`) opens weekly update pull requests for uv, npm, GitHub
Actions and Docker base images. Minor and patch updates are grouped.

## 6. Residual risks

- **No authentication.** This is the reason private features are local-only. Serving them to
  anyone else needs accounts, sessions and an ownership check on every portfolio query (ROADMAP,
  open decisions).
- **In-memory rate limits.** They hold for the single API process the deployment runs.
  Scaling out needs a shared counter store. Limits per address do not stop a distributed flood;
  put a CDN or provider-level protection in front if that matters.
- **CSP allows inline scripts and styles** on the web pages, because Next.js inlines its
  bootstrap scripts. Third-party origins are still refused. Nonce-based CSP needs dynamic
  rendering of every page and is left for later.
- **The local instance trusts its user.** `FINSIGHT_ENV=development` serves everything to
  anyone who can reach the port. The local Compose file binds ports to 127.0.0.1 for that
  reason; do not publish them.
- **Provider integrity.** FinSight validates SEC, price and rate responses, and records what
  failed, but cannot prove that a provider's numbers are right.
- **Live access unverified.** No live SEC, Tiingo or FRED request has been made from the
  development environment; their adapters are tested against recorded or synthetic responses.
