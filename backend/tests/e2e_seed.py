"""Seed a throwaway end-to-end database with SYNTHETIC SEC fixtures and prices. TEST-ONLY.

    uv run python -m tests.e2e_seed postgresql+psycopg://user:pass@host:5432/finsight_e2e

The database is migrated, every ingestion table is emptied, and the three synthetic companies
are ingested through the real pipeline, with the fixtures served by the in-memory test transport
(tests/sec_helpers.py). Nothing contacts SEC, and nothing here is reachable from production
code. The company names end in "(SYNTHETIC)" so the browser flow can never be mistaken for
real company data.

Two SYNTHETIC price series are imported through the real CSV price pipeline, as a user-provided
file would be: SYNTH-A (a stock) and SYNTH-IDX (a benchmark). Every price is invented; the
symbols start with SYNTH so they cannot be mistaken for real listings. No portfolio is created
here: the browser flow builds one through the UI.

To protect real data, the database name must end in ``_e2e``; anything else is refused.
"""

from __future__ import annotations

import sys
from datetime import date

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.market_data.csv_prices import CsvImportRequest, CsvPriceProvider, parse_price_csv
from app.market_data.pipeline import PricePipeline
from tests.conftest import reset_ingestion_tables, run_alembic
from tests.price_helpers import SYNTHETIC_BENCHMARK, SYNTHETIC_STOCK, price_csv, synthetic_closes
from tests.sec_helpers import DEVICES, INDUSTRIAL, SHELL, make_pipeline

# Five weekdays from Tuesday 2024-01-02 to Monday 2024-01-08. e2e/portfolios.spec.ts computes
# its expected holdings and returns from these exact closes.
PRICE_START = date(2024, 1, 2)
SYNTHETIC_PRICES = {
    SYNTHETIC_STOCK: ("stock", ["100", "102", "104", "103", "110"]),
    SYNTHETIC_BENCHMARK: ("etf", ["400", "404", "408", "406", "420"]),
}


def seed_prices(engine: Engine) -> None:
    pipeline = PricePipeline(sessionmaker(bind=engine))
    for symbol, (security_type, closes) in SYNTHETIC_PRICES.items():
        request = CsvImportRequest(
            symbol=symbol,
            currency="USD",
            name=f"{symbol} (SYNTHETIC)",
            security_type=security_type,
        )
        frame = parse_price_csv(price_csv(synthetic_closes(PRICE_START, closes)), request)
        summary = pipeline.import_prices(
            CsvPriceProvider(frame),
            symbol,
            run_type="price_import",
            trigger="e2e_seed",
            security_type=security_type,
        )
        if summary.status not in {"succeeded", "partial"}:
            raise SystemExit(f"Seeding {symbol} prices failed: {summary.status}")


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
        pipeline.ingest_companies([DEVICES, INDUSTRIAL, SHELL])
        seed_prices(engine)
    finally:
        engine.dispose()
    print(
        f"Seeded '{name}' with the SYNTHETIC fixture companies {DEVICES}, {INDUSTRIAL}, {SHELL} "
        f"and SYNTHETIC prices for {', '.join(SYNTHETIC_PRICES)}."
    )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python -m tests.e2e_seed <database-url ending in _e2e>")
    seed(sys.argv[1])
