"""``python -m app.cli prices …``: price import, refresh and status."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any, TextIO

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.market_data import csv_prices, tiingo
from app.market_data.errors import PriceFileError
from app.market_data.pipeline import PricePipeline, PriceRunSummary
from app.market_data.provider import SECURITY_TYPES, MarketDataProvider
from app.models import DataSource, IngestionRun, MarketPrice, Security

ProviderFactory = Callable[[Settings], MarketDataProvider]


def add_price_commands(groups: Any) -> None:
    prices = groups.add_parser("prices", help="Market price import and refresh")
    commands = prices.add_subparsers(dest="command", required=True)

    cmd = commands.add_parser(
        "import-csv",
        help="Import a CSV file of daily prices you supply (stored as user-provided)",
        description=csv_prices.__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    cmd.add_argument("--symbol", required=True, help="Ticker symbol, e.g. SPY")
    cmd.add_argument("--file", type=Path, required=True, help="Path to the CSV file")
    cmd.add_argument(
        "--currency", required=True, help="ISO currency of the prices, e.g. USD (never guessed)"
    )
    cmd.add_argument("--name", help="Security name to record if none is stored")
    cmd.add_argument("--exchange", help="Exchange to record if none is stored")
    cmd.add_argument("--security-type", choices=SECURITY_TYPES)
    cmd.add_argument("--json", action="store_true", help="Print the summary as JSON")

    cmd = commands.add_parser(
        "refresh",
        help="Fetch daily prices from the configured provider (MARKET_DATA_PROVIDER=tiingo)",
    )
    cmd.add_argument("--symbol", action="append", required=True, help="Repeatable")
    cmd.add_argument(
        "--start",
        type=date.fromisoformat,
        help="First date (YYYY-MM-DD). Default: the earliest stored date for the symbol, or "
        "365 days ago",
    )
    cmd.add_argument("--end", type=date.fromisoformat, help="Last date (default: latest)")
    cmd.add_argument("--security-type", choices=SECURITY_TYPES)
    cmd.add_argument("--json", action="store_true")

    cmd = commands.add_parser("status", help="Stored prices and recent price runs")
    cmd.add_argument("--limit", type=int, default=10)
    cmd.add_argument("--json", action="store_true")


def run_price_command(
    args: argparse.Namespace,
    settings: Settings,
    factory: sessionmaker[Session],
    out: TextIO,
    provider_factory: ProviderFactory | None,
) -> list[PriceRunSummary] | None:
    """Returns run summaries (or None for ``status``). Raises MarketDataConfigurationError
    before any request when the provider is not configured."""
    pipeline = PricePipeline(factory)
    if args.command == "status":
        _status(factory, args, out)
        return None
    if args.command == "import-csv":
        content = _read_file(args.file)
        frame = csv_prices.parse_price_csv(
            content,
            csv_prices.CsvImportRequest(
                symbol=args.symbol,
                currency=args.currency,
                name=args.name,
                exchange=args.exchange,
                security_type=args.security_type,
            ),
        )
        summary = pipeline.import_prices(
            csv_prices.CsvPriceProvider(frame),
            frame.symbol,
            run_type="price_import",
            parameters={
                "file_name": args.file.name,
                "file_sha256": hashlib.sha256(content).hexdigest(),
                "file_bytes": len(content),
                "currency": frame.currency,
            },
            security_type=args.security_type,
        )
        return [summary]

    build = provider_factory or tiingo.build_tiingo_client
    provider = build(settings)  # raises MarketDataConfigurationError without key/provider
    try:
        summaries = []
        for symbol in args.symbol:
            start = args.start or pipeline.default_refresh_start(symbol, provider.source_code)
            summaries.append(
                pipeline.import_prices(
                    provider,
                    symbol,
                    run_type="price_refresh",
                    start=start,
                    end=args.end,
                    security_type=args.security_type,
                )
            )
        return summaries
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()


def _read_file(path: Path) -> bytes:
    try:
        if path.stat().st_size > csv_prices.MAX_FILE_BYTES:
            raise PriceFileError(
                [f"the file is larger than {csv_prices.MAX_FILE_BYTES // 1024 // 1024} MB"]
            )
        return path.read_bytes()
    except OSError as exc:
        raise ValueError(f"Cannot read {path}: {exc.strerror or exc}") from None


def report_price_runs(summaries: list[PriceRunSummary], as_json: bool, out: TextIO) -> None:
    if as_json:
        out.write(json.dumps([s.as_dict() for s in summaries], indent=2, default=str) + "\n")
        return
    for s in summaries:
        label = "user-provided CSV" if s.source == csv_prices.SOURCE_CODE else s.source
        out.write(
            f"Run {s.run_id} ({s.run_type}, {label}) {s.symbol}: {s.status}\n"
            f"  rows received {s.rows_received}, stored {s.rows_stored} "
            f"(new {s.rows_inserted}, changed {s.rows_updated}, unchanged {s.rows_unchanged}), "
            f"excluded {s.rows_excluded}\n"
            f"  dates {s.first_date or '-'} to {s.last_date or '-'}; "
            f"warnings {s.validation_warnings}, failures {s.validation_failures}; "
            f"provider requests {s.api_requests}\n"
        )
        for finding in s.findings:
            out.write(f"  [{finding['status']}] {finding['message']}\n")
        if s.error_summary:
            out.write(f"  error: {s.error_summary}\n")


def _status(factory: sessionmaker[Session], args: argparse.Namespace, out: TextIO) -> None:
    with factory() as session:
        sources = session.scalars(
            select(DataSource).where(DataSource.source_type == "market_prices")
        ).all()
        source_ids = [s.id for s in sources]
        coverage = session.execute(
            select(
                Security.symbol,
                DataSource.code,
                func.count(),
                func.min(MarketPrice.price_date),
                func.max(MarketPrice.price_date),
            )
            .join(Security, Security.id == MarketPrice.security_id)
            .join(DataSource, DataSource.id == MarketPrice.data_source_id)
            .group_by(Security.symbol, DataSource.code)
            .order_by(Security.symbol, DataSource.code)
        ).all()
        runs = session.scalars(
            select(IngestionRun)
            .where(IngestionRun.data_source_id.in_(source_ids))
            .order_by(IngestionRun.started_at.desc())
            .limit(args.limit)
        ).all()
        data: dict[str, Any] = {
            "sources": [{"code": s.code, "enabled": s.enabled} for s in sources],
            "coverage": [
                {"symbol": c[0], "source": c[1], "prices": c[2], "first": c[3], "last": c[4]}
                for c in coverage
            ],
            "recent_runs": [
                {
                    "id": r.id,
                    "run_type": r.run_type,
                    "status": r.status,
                    "started_at": r.started_at,
                    "records_processed": r.records_processed,
                    "records_failed": r.records_failed,
                    "error_summary": r.error_summary,
                }
                for r in runs
            ],
        }
    if args.json:
        out.write(json.dumps(data, indent=2, default=str) + "\n")
        return
    for source in data["sources"]:
        out.write(f"{source['code']}: {'enabled' if source['enabled'] else 'disabled'}\n")
    if not data["coverage"]:
        out.write("No prices stored.\n")
    for c in data["coverage"]:
        out.write(
            f"  {c['symbol']} ({c['source']}): {c['prices']} prices, {c['first']} to {c['last']}\n"
        )
    for r in data["recent_runs"]:
        out.write(
            f"  run {r['id']} {r['run_type']} {r['status']} started {r['started_at']}"
            f" rows={r['records_processed']} excluded={r['records_failed']}\n"
        )
