"""Seed a throwaway end-to-end database with SYNTHETIC SEC fixtures and prices. TEST-ONLY.

    uv run python -m tests.e2e_seed postgresql+psycopg://user:pass@host:5432/finsight_e2e

The database is migrated, every ingestion table is emptied, and the four synthetic companies
are ingested through the real pipeline, with the fixtures served by the in-memory test transport
(tests/sec_helpers.py). Nothing contacts SEC, and nothing here is reachable from production
code. The company names end in "(SYNTHETIC)" so the browser flow can never be mistaken for
real company data.

Two short SYNTHETIC price series are imported through the real CSV price pipeline, as a
user-provided file would be: SYNTH-A (a stock) and SYNTH-IDX (a benchmark). Every price is
invented; the symbols start with SYNTH so they cannot be mistaken for real listings.

For risk analytics, three longer SYNTHETIC series (130 weekdays) go through the same pipeline:
SYNTH-MKT (a benchmark) and FXDV and FXIN, the tickers of two synthetic fixture companies, so
their sectors classify through the fixture SIC codes. Their daily returns follow fixed invented
cycles (``risk_closes``). A SYNTHETIC DTB3 risk-free series covering the same dates is imported
through the real rate CSV pipeline, labelled user-provided like any owner-supplied file. None of
it is market data, and nothing contacts a price or rate provider.

For forecasting, one more SYNTHETIC series of 421 weekdays from 2023-01-02, SYNTH-TREND, goes
through the same pipeline. Its daily log returns alternate 60-day up and down regimes plus seeded
noise (``trend_closes``), so the momentum model has something real to find; the fourth fixture
company, Fixture Seasonal Retail Co. (SYNTHETIC), supplies 28 quarters of seasonal revenue.

No portfolio or forecast run is created here: the browser flows build them through the UI.

To protect real data, the database name must end in ``_e2e``; anything else is refused.
"""

from __future__ import annotations

import math
import random
import sys
from datetime import date
from decimal import Decimal

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.market_data.csv_prices import CsvImportRequest, CsvPriceProvider, parse_price_csv
from app.market_data.pipeline import PricePipeline
from app.reference_rates.csv_rates import CsvRateProvider, parse_rate_csv
from app.reference_rates.pipeline import RatePipeline
from tests.conftest import reset_ingestion_tables, run_alembic
from tests.price_helpers import (
    SYNTHETIC_BENCHMARK,
    SYNTHETIC_STOCK,
    price_csv,
    synthetic_closes,
    weekdays,
)
from tests.rate_helpers import rate_csv
from tests.sec_helpers import DEVICES, INDUSTRIAL, RETAIL, SHELL, make_pipeline

# Five weekdays from Tuesday 2024-01-02 to Monday 2024-01-08. e2e/portfolios.spec.ts computes
# its expected holdings and returns from these exact closes.
PRICE_START = date(2024, 1, 2)
SYNTHETIC_PRICES = {
    SYNTHETIC_STOCK: ("stock", ["100", "102", "104", "103", "110"]),
    SYNTHETIC_BENCHMARK: ("etf", ["400", "404", "408", "406", "420"]),
}

# Longer SYNTHETIC series for risk analytics: 130 weekdays from 2024-01-02 (129 daily returns).
# Each daily return repeats a fixed invented cycle; the stocks add their own small cycle to a
# multiple of the benchmark's. e2e/risk.seeded.spec.ts reads the measures from the API.
RISK_DAYS = 130
MARKET_CYCLE = ("0.010", "-0.006", "0.004", "-0.012", "0.008", "0.002", "-0.004")
RISK_SERIES = {
    # symbol: (security type, first close, benchmark multiple, own cycle)
    "SYNTH-MKT": ("etf", "400", "1", ("0",)),
    "FXDV": ("stock", "50", "1.5", ("0.003", "-0.002", "0", "-0.001")),
    "FXIN": ("stock", "80", "0.5", ("-0.002", "0.004", "-0.001")),
}
# SYNTHETIC 3-month bill rates, percent per year, one per weekday; one date has no value, the
# way FRED marks a holiday.
RISK_FREE_SERIES = "DTB3"

# A SYNTHETIC trending series for return forecasts: 421 weekdays (420 daily returns).
TREND_SYMBOL = "SYNTH-TREND"
TREND_START = date(2023, 1, 2)
TREND_RETURNS = 420


def risk_closes(first: str, multiple: str, cycle: tuple[str, ...]) -> list[Decimal]:
    closes = [Decimal(first)]
    for day in range(1, RISK_DAYS):
        market = Decimal(MARKET_CYCLE[day % len(MARKET_CYCLE)])
        own = Decimal(cycle[day % len(cycle)])
        change = Decimal(multiple) * market + own
        closes.append((closes[-1] * (1 + change)).quantize(Decimal("0.01")))
    return closes


def trend_closes() -> list[Decimal]:
    closes = [Decimal("100.00")]
    level = 100.0
    for t in range(TREND_RETURNS):
        regime = 0.004 if math.sin(2 * math.pi * t / 120) >= 0 else -0.004
        level *= math.exp(regime + random.Random(t).gauss(0, 0.004))
        closes.append(Decimal(f"{level:.2f}"))
    return closes


def synthetic_risk_free() -> list[tuple[date, str | None]]:
    rows: list[tuple[date, str | None]] = []
    for index, day in enumerate(weekdays(PRICE_START, RISK_DAYS)):
        value = None if index == 40 else ("5.25" if index < 65 else "5.20")
        rows.append((day, value))
    return rows


def _import_prices(
    pipeline: PricePipeline, symbol: str, security_type: str, rows: list[tuple[date, Decimal]]
) -> None:
    request = CsvImportRequest(
        symbol=symbol,
        currency="USD",
        name=f"{symbol} (SYNTHETIC)",
        security_type=security_type,
    )
    frame = parse_price_csv(price_csv(rows), request)
    summary = pipeline.import_prices(
        CsvPriceProvider(frame),
        symbol,
        run_type="price_import",
        trigger="e2e_seed",
        security_type=security_type,
    )
    if summary.status not in {"succeeded", "partial"}:
        raise SystemExit(f"Seeding {symbol} prices failed: {summary.status}")


def seed_prices(engine: Engine) -> None:
    pipeline = PricePipeline(sessionmaker(bind=engine))
    for symbol, (security_type, closes) in SYNTHETIC_PRICES.items():
        _import_prices(pipeline, symbol, security_type, synthetic_closes(PRICE_START, closes))


def seed_risk_data(engine: Engine) -> None:
    pipeline = PricePipeline(sessionmaker(bind=engine))
    days = weekdays(PRICE_START, RISK_DAYS)
    for symbol, (security_type, first, multiple, cycle) in RISK_SERIES.items():
        rows = list(zip(days, risk_closes(first, multiple, cycle), strict=True))
        _import_prices(pipeline, symbol, security_type, rows)
    frame = parse_rate_csv(rate_csv(synthetic_risk_free()), RISK_FREE_SERIES)
    summary = RatePipeline(sessionmaker(bind=engine)).import_rates(
        CsvRateProvider(frame), RISK_FREE_SERIES, run_type="rate_import", trigger="e2e_seed"
    )
    if summary.status not in {"succeeded", "partial"}:
        raise SystemExit(f"Seeding {RISK_FREE_SERIES} rates failed: {summary.status}")


def seed_forecast_prices(engine: Engine) -> None:
    pipeline = PricePipeline(sessionmaker(bind=engine))
    days = weekdays(TREND_START, TREND_RETURNS + 1)
    _import_prices(pipeline, TREND_SYMBOL, "stock", list(zip(days, trend_closes(), strict=True)))


def seed(database_url: str) -> None:
    name = make_url(database_url).database or ""
    if not name.endswith("_e2e"):
        raise SystemExit(
            f"Refusing to seed '{name}': the end-to-end database name must end in _e2e."
        )
    run_alembic(database_url, "head")
    engine = create_engine(database_url)
    try:
        reset_ingestion_tables(engine)
        pipeline = make_pipeline(engine)
        pipeline.refresh_ticker_map()
        pipeline.ingest_companies([DEVICES, INDUSTRIAL, SHELL, RETAIL])
        seed_prices(engine)
        seed_risk_data(engine)
        seed_forecast_prices(engine)
    finally:
        engine.dispose()
    print(
        f"Seeded '{name}' with the SYNTHETIC fixture companies {DEVICES}, {INDUSTRIAL}, {SHELL}, "
        f"{RETAIL}, SYNTHETIC prices for "
        f"{', '.join([*SYNTHETIC_PRICES, *RISK_SERIES, TREND_SYMBOL])} and SYNTHETIC "
        f"{RISK_FREE_SERIES} rates."
    )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python -m tests.e2e_seed <database-url ending in _e2e>")
    seed(sys.argv[1])
