"""Build a scaled SYNTHETIC dataset and time the API's heaviest reads against it.

Not part of the test suite. Everything it writes is invented: companies cloned from the
SYNTHETIC SEC fixtures under CIKs 98xxxxxxxx (more years, plus unmapped concepts, as real
filers have), SYNTH-P* securities with generated prices, and one portfolio. No network access.

    uv run python -m tests.perf.scaled build --database-url URL [--companies 60]
    uv run python -m tests.perf.scaled measure --database-url URL [--explain]

Use a throwaway database: ``build`` refuses one that already holds companies. Results are
written up in docs/PERFORMANCE.md.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import random
import statistics
import time
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import sessionmaker

from app.ingestion.sec.pipeline import SecPipeline
from app.main import create_app
from app.market_data.pipeline import PricePipeline
from app.market_data.provider import PriceBar, PriceFrame
from app.schemas.portfolios import PortfolioIn, TransactionIn
from app.services import portfolios as portfolio_service
from tests.conftest import VALID_SEC_USER_AGENT, make_settings
from tests.sec_helpers import DEVICES, INDUSTRIAL, RETAIL, FixtureTransport, fixture_bytes
from tests.sec_helpers import make_client as make_sec_client

TEMPLATES = (DEVICES, INDUSTRIAL, RETAIL)
YEARS = 12  # fiscal years per company, shifted back from the template's
EXTRA_CONCEPTS = 150  # unmapped concepts per company
SECURITIES = 60
TRADING_DAYS = 2520  # ten years of weekdays
TRANSACTIONS = 600


def _shift(value: str, years: int) -> str:
    day = date.fromisoformat(value)
    try:
        return day.replace(year=day.year - years).isoformat()
    except ValueError:  # 29 February
        return day.replace(year=day.year - years, day=28).isoformat()


def _accn(cik: str, accn: str, years: int) -> str:
    parts = accn.split("-")
    if len(parts) != 3 or not parts[1].isdigit():
        return accn  # the fixtures' deliberately malformed accession stays malformed
    _, yy, seq = parts
    return f"{cik}-{(int(yy) - years) % 100:02d}-{seq}"


def _entries(entries: list[dict[str, Any]], cik: str, scale: float) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for years in range(YEARS):
        for entry in entries:
            item = dict(entry)
            for key in ("start", "end", "filed"):
                if key in item:
                    item[key] = _shift(item[key], years)
            item["fy"] = item["fy"] - years
            item["accn"] = _accn(cik, item["accn"], years)
            if "frame" in item:
                item["frame"] = item["frame"].replace(
                    item["frame"][2:6], str(int(item["frame"][2:6]) - years)
                )
            if isinstance(item["val"], int | float):
                item["val"] = round(item["val"] * scale * (0.97**years))
            out.append(item)
    return out


def company_routes(count: int) -> tuple[dict[str, bytes], list[str]]:
    routes: dict[str, bytes] = {}
    ciks: list[str] = []
    for index in range(count):
        template = TEMPLATES[index % len(TEMPLATES)]
        cik = f"98{index:08d}"
        scale = 0.5 + (index % 17) / 10
        facts = json.loads(fixture_bytes(f"SYNTHETIC_companyfacts_CIK{template}.json"))
        facts["cik"] = int(cik)
        facts["entityName"] = f"Perf Company {index} (SYNTHETIC)"
        for namespace in facts["facts"].values():
            for concept in namespace.values():
                for unit, entries in concept["units"].items():
                    concept["units"][unit] = _entries(entries, cik, scale)
        revenue = next(iter(facts["facts"]["us-gaap"].values()))
        for extra in range(EXTRA_CONCEPTS):
            clone = copy.deepcopy(revenue)
            clone["label"] = f"Synthetic unmapped concept {extra}"
            facts["facts"]["us-gaap"][f"SyntheticUnmappedConcept{extra}"] = clone
        submissions = json.loads(fixture_bytes(f"SYNTHETIC_submissions_CIK{template}.json"))
        submissions["cik"] = cik
        submissions["name"] = facts["entityName"]
        submissions["tickers"] = [f"PF{index:03d}"]
        recent = submissions["filings"]["recent"]
        recent["accessionNumber"] = [_accn(cik, a, 0) for a in recent["accessionNumber"]]
        routes[f"https://data.sec.gov/submissions/CIK{cik}.json"] = json.dumps(submissions).encode()
        routes[f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"] = json.dumps(
            facts
        ).encode()
        ciks.append(cik)
    return routes, ciks


class GeneratedPrices:
    """Random-walk SYNTH-P* prices (seeded, SYNTHETIC)."""

    source_code = "price_csv_import"
    requests_made = 0

    def __init__(self, end: date) -> None:
        self.days: list[date] = []
        day = end
        while len(self.days) < TRADING_DAYS:
            if day.weekday() < 5:
                self.days.append(day)
            day -= timedelta(days=1)
        self.days.reverse()

    def daily_prices(self, symbol: str, start: date | None, end: date | None) -> PriceFrame:
        rng = random.Random(symbol)
        level = 20 + rng.random() * 200
        bars: list[PriceBar] = []
        for day in self.days:
            level *= math.exp(rng.gauss(0.0003, 0.015))
            close = Decimal(f"{level:.4f}")
            bars.append(PriceBar(price_date=day, close=close, adj_close=close))
        return PriceFrame(symbol=symbol, currency="USD", bars=bars, security_type="stock")


def build(url: str, companies: int) -> None:
    engine = create_engine(url)
    with engine.connect() as connection:
        if connection.execute(text("SELECT count(*) FROM companies")).scalar_one():
            raise SystemExit("This database already holds companies; use a throwaway database.")
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    started = time.perf_counter()
    routes, ciks = company_routes(companies)
    settings = make_settings(database_url=url, sec_user_agent=VALID_SEC_USER_AGENT)
    pipeline = SecPipeline(factory, settings, make_sec_client(FixtureTransport(routes)))
    for batch in range(0, len(ciks), 20):
        summary = pipeline.ingest_companies(ciks[batch : batch + 20])
        print(f"companies {batch + 20}: {summary.status}")
    print(f"SEC ingestion: {time.perf_counter() - started:.1f}s")

    started = time.perf_counter()
    end = date(2026, 12, 11)
    provider = GeneratedPrices(end)
    prices = PricePipeline(factory)
    symbols = [f"SYNTH-P{i:03d}" for i in range(SECURITIES)]
    for symbol in symbols:
        prices.import_prices(provider, symbol, run_type="price_import", parameters={})
    print(f"Prices: {time.perf_counter() - started:.1f}s")

    started = time.perf_counter()
    rng = random.Random(7)
    with factory() as session:
        pid = portfolio_service.create_portfolio(
            session, PortfolioIn(name="Perf portfolio (SYNTHETIC)", benchmark_symbol=symbols[0])
        ).id
        portfolio_service.add_transaction(
            session,
            pid,
            TransactionIn.model_validate(
                {"txn_type": "deposit", "trade_date": provider.days[0], "amount": "10000000"}
            ),
        )
        held: dict[str, Decimal] = defaultdict(Decimal)
        for index in range(1, TRANSACTIONS):
            day_index = index * (TRADING_DAYS - 2) // TRANSACTIONS
            symbol = symbols[rng.randrange(SECURITIES)]
            frame_close = provider.daily_prices(symbol, None, None).bars[day_index].close
            selling = held[symbol] >= 10 and rng.random() < 0.3
            quantity = Decimal(5 if selling else 10)
            portfolio_service.add_transaction(
                session,
                pid,
                TransactionIn.model_validate(
                    {
                        "txn_type": "sell" if selling else "buy",
                        "trade_date": provider.days[day_index],
                        "symbol": symbol,
                        "quantity": quantity,
                        "price": frame_close.quantize(Decimal("0.01")),
                    }
                ),
            )
            held[symbol] += -quantity if selling else quantity
    print(f"Portfolio: {time.perf_counter() - started:.1f}s")
    with engine.begin() as connection:
        connection.execute(text("ANALYZE"))
    engine.dispose()


@contextmanager
def statements(engine: Engine) -> Iterator[list[tuple[float, str, Any]]]:
    captured: list[tuple[float, str, Any]] = []

    def before(conn: Any, cursor: Any, sql: str, params: Any, context: Any, many: bool) -> None:
        conn.info.setdefault("started", []).append(time.perf_counter())

    def after(conn: Any, cursor: Any, sql: str, params: Any, context: Any, many: bool) -> None:
        started = conn.info["started"].pop()
        captured.append(((time.perf_counter() - started) * 1000, sql, params))

    event.listen(engine, "before_cursor_execute", before)
    event.listen(engine, "after_cursor_execute", after)
    try:
        yield captured
    finally:
        event.remove(engine, "before_cursor_execute", before)
        event.remove(engine, "after_cursor_execute", after)


def endpoints(url: str) -> list[str]:
    engine = create_engine(url)
    with engine.connect() as connection:
        cik = connection.execute(text("SELECT cik FROM companies ORDER BY cik LIMIT 1")).scalar()
        ciks = connection.execute(text("SELECT cik FROM companies ORDER BY cik LIMIT 5")).scalars()
        pid = connection.execute(text("SELECT id FROM portfolios LIMIT 1")).scalar()
        fact = connection.execute(
            text("SELECT id FROM normalized_facts WHERE cik = :cik LIMIT 1"),
            {"cik": cik},
        ).scalar()
        compare = ",".join(ciks)
    engine.dispose()
    return [
        "/api/v1/companies?limit=50",
        "/api/v1/companies?q=perf%20company%201",
        f"/api/v1/companies/{cik}",
        f"/api/v1/companies/{cik}/filings",
        f"/api/v1/companies/{cik}/facts",
        f"/api/v1/companies/{cik}/facts/{fact}/source",
        f"/api/v1/companies/{cik}/data-quality",
        f"/api/v1/companies/{cik}/statements/income_statement",
        f"/api/v1/companies/{cik}/metrics",
        f"/api/v1/comparisons?ciks={compare}",
        "/api/v1/data-sources",
        "/api/v1/pipeline/runs",
        f"/api/v1/portfolios/{pid}/holdings",
        f"/api/v1/portfolios/{pid}/transactions",
        f"/api/v1/portfolios/{pid}/performance",
        f"/api/v1/risk/portfolios/{pid}",
        "/api/v1/risk/securities/SYNTH-P001",
        "/api/v1/risk/correlation?symbols=SYNTH-P001,SYNTH-P002,SYNTH-P003,SYNTH-P004",
    ]


def measure(url: str, explain: bool, repeat: int) -> None:
    app = create_app(make_settings(database_url=url, log_level="ERROR"))
    with TestClient(app) as client:
        engine = app.state.engine
        sizes = {}
        with engine.connect() as connection:
            for table in (
                "companies",
                "sec_raw_facts",
                "normalized_facts",
                "normalized_fact_sources",
                "sec_filings",
                "market_prices",
                "portfolio_transactions",
                "ingestion_runs",
                "validation_results",
            ):
                sizes[table] = connection.execute(text(f"SELECT count(*) FROM {table}")).scalar()
        print("rows:", json.dumps(sizes))
        print(f"{'endpoint':<75} {'status':>6} {'median ms':>10} {'queries':>8} {'sql ms':>8}")
        slowest: list[tuple[float, str, Any]] = []
        for path in endpoints(url):
            client.get(path)  # warm caches
            times: list[float] = []
            with statements(engine) as captured:
                for _ in range(repeat):
                    started = time.perf_counter()
                    response = client.get(path)
                    times.append((time.perf_counter() - started) * 1000)
            per_call = len(captured) // repeat
            sql_ms = sum(c[0] for c in captured) / repeat
            print(
                f"{path[:75]:<75} {response.status_code:>6} {statistics.median(times):>10.1f}"
                f" {per_call:>8} {sql_ms:>8.1f}"
            )
            slowest.extend(captured[:per_call])
        if explain:
            slowest.sort(key=lambda c: -c[0])
            for elapsed, sql, params in slowest[:8]:
                print(f"\n-- {elapsed:.1f} ms\n{sql}\n-- params: {params}")
                with engine.connect() as connection:
                    raw = connection.connection.driver_connection
                    assert raw is not None
                    with raw.cursor() as cursor:
                        cursor.execute("EXPLAIN (ANALYZE, BUFFERS) " + sql, params)
                        for (line,) in cursor.fetchall():
                            print(line)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    cmd = commands.add_parser("build")
    cmd.add_argument("--database-url", required=True)
    cmd.add_argument("--companies", type=int, default=60)
    cmd = commands.add_parser("measure")
    cmd.add_argument("--database-url", required=True)
    cmd.add_argument("--explain", action="store_true")
    cmd.add_argument("--repeat", type=int, default=5)
    args = parser.parse_args()
    if args.command == "build":
        build(args.database_url, args.companies)
    else:
        measure(args.database_url, args.explain, args.repeat)


if __name__ == "__main__":
    main()
