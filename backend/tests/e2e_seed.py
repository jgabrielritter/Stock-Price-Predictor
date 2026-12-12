"""Seed a throwaway end-to-end database with the SYNTHETIC SEC fixtures. TEST-ONLY.

    uv run python -m tests.e2e_seed postgresql+psycopg://user:pass@host:5432/finsight_e2e

The database is migrated, every ingestion table is emptied, and the three synthetic companies
are ingested through the real pipeline, with the fixtures served by the in-memory test transport
(tests/sec_helpers.py). Nothing contacts SEC, and nothing here is reachable from production
code. The company names end in "(SYNTHETIC)" so the browser flow can never be mistaken for
real company data.

To protect real data, the database name must end in ``_e2e``; anything else is refused.
"""

from __future__ import annotations

import sys

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url

from tests.conftest import reset_ingestion_tables, run_alembic
from tests.sec_helpers import DEVICES, INDUSTRIAL, SHELL, make_pipeline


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
    finally:
        engine.dispose()
    print(f"Seeded '{name}' with the SYNTHETIC fixture companies {DEVICES}, {INDUSTRIAL}, {SHELL}.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python -m tests.e2e_seed <database-url ending in _e2e>")
    seed(sys.argv[1])
