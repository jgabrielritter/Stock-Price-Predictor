"""``python -m app.cli rates …``: risk-free rate import, refresh and status."""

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
from app.models import DataSource, IngestionRun, ReferenceRateObservation
from app.reference_rates import csv_rates, fred
from app.reference_rates.errors import RateFileError
from app.reference_rates.pipeline import RatePipeline, RateRunSummary
from app.reference_rates.provider import DEFAULT_SERIES, RateProvider

RateProviderFactory = Callable[[Settings], RateProvider]


def add_rate_commands(groups: Any) -> None:
    rates = groups.add_parser("rates", help="Risk-free rate import and refresh")
    commands = rates.add_subparsers(dest="command", required=True)

    cmd = commands.add_parser(
        "import-csv",
        help="Import a CSV file of daily rates you supply (stored as user-provided)",
        description=csv_rates.__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    cmd.add_argument("--file", type=Path, required=True, help="Path to the CSV file")
    cmd.add_argument(
        "--series", default=DEFAULT_SERIES, help=f"Series code (default {DEFAULT_SERIES})"
    )
    cmd.add_argument("--json", action="store_true", help="Print the summary as JSON")

    cmd = commands.add_parser("refresh", help="Fetch observations from FRED (needs FRED_API_KEY)")
    cmd.add_argument("--series", action="append", help=f"Repeatable (default {DEFAULT_SERIES})")
    cmd.add_argument(
        "--start",
        type=date.fromisoformat,
        help="First date (YYYY-MM-DD). Default: the earliest stored date for the series, or "
        "about five years ago",
    )
    cmd.add_argument("--end", type=date.fromisoformat, help="Last date (default: latest)")
    cmd.add_argument("--json", action="store_true")

    cmd = commands.add_parser("status", help="Stored rates and recent rate runs")
    cmd.add_argument("--limit", type=int, default=10)
    cmd.add_argument("--json", action="store_true")


def run_rate_command(
    args: argparse.Namespace,
    settings: Settings,
    factory: sessionmaker[Session],
    out: TextIO,
    provider_factory: RateProviderFactory | None,
) -> list[RateRunSummary] | None:
    """Returns run summaries (or None for ``status``). Raises MarketDataConfigurationError
    before any request when FRED is not configured."""
    pipeline = RatePipeline(factory)
    if args.command == "status":
        _status(factory, args, out)
        return None
    if args.command == "import-csv":
        content = _read_file(args.file)
        frame = csv_rates.parse_rate_csv(content, args.series)
        summary = pipeline.import_rates(
            csv_rates.CsvRateProvider(frame),
            frame.series_code,
            run_type="rate_import",
            parameters={
                "file_name": args.file.name,
                "file_sha256": hashlib.sha256(content).hexdigest(),
                "file_bytes": len(content),
            },
        )
        return [summary]

    build = provider_factory or fred.build_fred_client
    provider = build(settings)  # raises MarketDataConfigurationError without a usable key
    try:
        summaries = []
        for series in args.series or [DEFAULT_SERIES]:
            start = args.start or pipeline.default_refresh_start(series, provider.source_code)
            summaries.append(
                pipeline.import_rates(
                    provider, series, run_type="rate_refresh", start=start, end=args.end
                )
            )
        return summaries
    finally:
        close = getattr(provider, "close", None)
        if callable(close):
            close()


def _read_file(path: Path) -> bytes:
    try:
        if path.stat().st_size > csv_rates.MAX_FILE_BYTES:
            raise RateFileError(
                [f"the file is larger than {csv_rates.MAX_FILE_BYTES // 1024 // 1024} MB"]
            )
        return path.read_bytes()
    except OSError as exc:
        raise ValueError(f"Cannot read {path}: {exc.strerror or exc}") from None


def report_rate_runs(summaries: list[RateRunSummary], as_json: bool, out: TextIO) -> None:
    if as_json:
        out.write(json.dumps([s.as_dict() for s in summaries], indent=2, default=str) + "\n")
        return
    for s in summaries:
        label = "user-provided CSV" if s.source == csv_rates.SOURCE_CODE else s.source
        out.write(
            f"Run {s.run_id} ({s.run_type}, {label}) {s.series}: {s.status}\n"
            f"  observations received {s.rows_received}, without a value {s.rows_missing}, "
            f"stored {s.rows_stored} (new {s.rows_inserted}, changed {s.rows_updated}, "
            f"unchanged {s.rows_unchanged}), excluded {s.rows_excluded}\n"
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
            select(DataSource).where(DataSource.source_type == "reference_rates")
        ).all()
        coverage = session.execute(
            select(
                ReferenceRateObservation.series_code,
                DataSource.code,
                func.count(),
                func.min(ReferenceRateObservation.obs_date),
                func.max(ReferenceRateObservation.obs_date),
            )
            .join(DataSource, DataSource.id == ReferenceRateObservation.data_source_id)
            .group_by(ReferenceRateObservation.series_code, DataSource.code)
            .order_by(ReferenceRateObservation.series_code, DataSource.code)
        ).all()
        runs = session.scalars(
            select(IngestionRun)
            .where(IngestionRun.data_source_id.in_([s.id for s in sources]))
            .order_by(IngestionRun.started_at.desc())
            .limit(args.limit)
        ).all()
        data: dict[str, Any] = {
            "sources": [{"code": s.code, "enabled": s.enabled} for s in sources],
            "coverage": [
                {"series": c[0], "source": c[1], "observations": c[2], "first": c[3], "last": c[4]}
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
        out.write("No rates stored.\n")
    for c in data["coverage"]:
        out.write(
            f"  {c['series']} ({c['source']}): {c['observations']} observations, "
            f"{c['first']} to {c['last']}\n"
        )
    for r in data["recent_runs"]:
        out.write(
            f"  run {r['id']} {r['run_type']} {r['status']} started {r['started_at']}"
            f" rows={r['records_processed']} excluded={r['records_failed']}\n"
        )
