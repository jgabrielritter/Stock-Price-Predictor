# Performance

Phase 8 measured the API's heaviest reads on a scaled SYNTHETIC dataset, looked at their query
plans, and fixed what the measurements showed. Every number here comes from a run of
`backend/tests/perf/scaled.py`, in the development container: a shared CPU, PostgreSQL 16 on
the same host, requests through FastAPI's test client, median of 5. Treat them as relative
figures, not as a production benchmark.

## 1. The dataset

```bash
cd backend
uv run python -m tests.perf.scaled build --database-url "$PERF_DATABASE_URL" --companies 30
uv run python -m tests.perf.scaled measure --database-url "$PERF_DATABASE_URL" --explain
```

`build` refuses a database that already holds companies; use a throwaway one. Everything it
writes is invented:

- 30 companies cloned from the SYNTHETIC SEC fixtures, with 12 fiscal years each and 150
  unmapped concepts (real filers report many concepts FinSight does not map): **1.61 million
  raw facts**, 10,476 normalized facts.
- 60 securities with ten years of generated daily prices: **151,200 prices**.
- One portfolio with 600 transactions across all 60 securities.

## 2. Results

| Endpoint | Before | After | Queries before → after |
|---|---:|---:|---:|
| `GET /portfolios/{id}/holdings` | 735 ms | **53 ms** | 125 → 6 |
| `GET /portfolios/{id}/performance` | 1,060 ms | **875 ms** | 130 → 10 |
| `GET /risk/portfolios/{id}` | 941 ms | **785 ms** | 193 → 14 |
| SEC ingestion, one company with 142,000 facts | 64 s | **28 s** | |
| SEC ingestion, one company with 17,000 facts | 6.8 s | **3.2 s** | |

"Before" was measured on the same prices and portfolio with 3 companies; "after" with 30. The
portfolio endpoints read the same rows in both. Every other endpoint was already fast at
30 companies, with 1.6 million raw facts:

| Endpoint | Median | Queries |
|---|---:|---:|
| Company list and search | 12 ms | 2 |
| Company profile, filings, facts, fact lineage | 11–27 ms | 4–7 |
| Statements, metrics, data quality | 25–29 ms | 2–5 |
| Comparison of 5 companies | 61 ms | 10 |
| Security risk, correlation of 4 securities | 15–68 ms | 7–9 |
| Data sources | 118 ms | 49 |

## 3. What changed

1. **Price coverage in one query.** The latest close for each security and source came from one
   query per row. A grouped subquery is now joined to the latest price on the primary key
   (`app/services/market.py`, `_coverage`).
2. **All price series in one query.** Valuation prices were loaded one security at a time.
   They now come in one query for every (security, source) pair.
3. **Holdings read one price per security.** A valuation on one day needs only the latest price
   on or before it. That price is fetched with a `LATERAL ... ORDER BY price_date DESC LIMIT 1`,
   one backward probe of the primary key per security, instead of loading ten years of prices.
4. **Held quantities summed once per transaction day.** The daily performance loop
   re-summed every lot of every position on every day. It now does so only on days when a
   transaction changed them.
5. **Sector lookups batched.** Portfolio risk looked up each holding's company profile
   separately. Now it takes two queries in all.
6. **SEC raw facts inserted with one compiled statement.** Each 2,000-row batch was a new
   statement with 36,000 bound parameters, compiled again every time. The insert is now executed
   with many parameter sets: SQLAlchemy compiles it once and sends multi-row batches.

## 4. Query plans and indexes

`measure --explain` runs `EXPLAIN (ANALYZE, BUFFERS)` on the slowest statements. No new index
was needed:

- The latest-price lookup uses `pk_market_prices (security_id, price_date, data_source_id)`
  backwards, one probe per security.
- The full-series load and the coverage aggregate read every price of the requested
  securities. In this dataset that is the whole table, so the planner chooses a parallel
  sequential scan, which is the right plan.
- Company pages use `ix_normalized_facts_cik_version` and the raw-fact indexes on `cik`.

## 5. HTTP caching

Every successful JSON `GET` carries an `ETag` (a hash of the body) and
`Cache-Control: no-cache`. The browser revalidates on each use and gets `304 Not Modified`,
without a body, while the data is unchanged. Errors, rate-limit refusals and health checks are
`no-store`. Responses are not cached on the server: the database is small and changes only
when the operator ingests.

## 6. Known costs

- **Performance and risk over long histories are bound by Python.** Most of the remaining
  ~0.8 s goes to building 151,000 price points and valuing the portfolio on 2,500 days, with
  exact decimals. A typical portfolio is far smaller. Loading only the prices from the first
  transaction onward would help when the history is much longer than the portfolio.
- **Data sources counts every stored record exactly.** `count(*)` over 1.6 million raw facts
  takes ~55 ms, and grows linearly with the data.
- **SEC ingestion** runs at about 5,000 facts a second, now bound by psycopg parsing large
  multi-row statements. Loading through `COPY` would be faster, if many companies are ever
  ingested at once.
