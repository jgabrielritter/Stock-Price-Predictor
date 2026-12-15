"""FinSight command-line jobs.

    uv run python -m app.cli sec --help
    uv run python -m app.cli prices --help
    uv run python -m app.cli rates --help
    uv run python -m app.cli demo --help
    uv run python -m app.cli reports --help

Exit codes: 0 succeeded · 1 failed · 2 usage error · 3 configuration error ·
4 partially succeeded (some companies, steps, price or rate rows failed; see the summary).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, TextIO

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import build_engine
from app.demo.cli import add_demo_commands, run_demo_command
from app.ingestion.sec.client import SecClient
from app.ingestion.sec.errors import SecConfigurationError
from app.ingestion.sec.parsers import normalize_cik
from app.ingestion.sec.pipeline import RunSummary, SecPipeline, TickerResolutionError
from app.market_data.cli import (
    ProviderFactory,
    add_price_commands,
    report_price_runs,
    run_price_command,
)
from app.market_data.errors import MarketDataConfigurationError, PriceFileError
from app.models import (
    Company,
    DataSource,
    IngestionRun,
    NormalizedFact,
    SecFiling,
    SecRawFact,
    SecTickerMapEntry,
)
from app.reference_rates.cli import (
    RateProviderFactory,
    add_rate_commands,
    report_rate_runs,
    run_rate_command,
)
from app.reference_rates.errors import RateFileError
from app.reports.cli import add_report_commands, run_report_command

EXIT_SUCCEEDED = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_CONFIGURATION = 3
EXIT_PARTIAL = 4
_RUN_EXIT = {"succeeded": EXIT_SUCCEEDED, "partial": EXIT_PARTIAL, "failed": EXIT_FAILED}


class ConfigurationProblem(Exception):
    pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__.splitlines()[0])
    groups = parser.add_subparsers(dest="group", required=True)
    sec = groups.add_parser("sec", help="SEC EDGAR ingestion jobs")
    commands = sec.add_subparsers(dest="command", required=True)

    def targets(cmd: argparse.ArgumentParser, *, required: bool = True) -> None:
        group = cmd.add_argument_group(
            "companies (repeatable; at least one)"
            if required
            else "companies (default: every company with stored facts)"
        )
        group.add_argument("--cik", action="append", default=[], help="SEC CIK, padded or not")
        group.add_argument(
            "--ticker", action="append", default=[], help="Ticker, resolved to a CIK"
        )
        group.add_argument(
            "--tickers-file", type=Path, help="File with one ticker or CIK per line (# comments)"
        )

    def json_flag(cmd: argparse.ArgumentParser) -> None:
        cmd.add_argument("--json", action="store_true", help="Print the summary as JSON")

    cmd = commands.add_parser("refresh-tickers", help="Download the SEC ticker/CIK/exchange map")
    json_flag(cmd)

    cmd = commands.add_parser("resolve", help="Look up a company by CIK, ticker or name (offline)")
    cmd.add_argument("query")
    json_flag(cmd)

    cmd = commands.add_parser(
        "ingest", help="Refresh metadata, then facts when new filings or staleness require it"
    )
    targets(cmd)
    cmd.add_argument("--force", action="store_true", help="Re-fetch and re-process all facts")
    cmd.add_argument(
        "--all-filing-pages",
        action="store_true",
        help="Also fetch older submissions pages (complete filing history)",
    )
    json_flag(cmd)

    cmd = commands.add_parser("refresh-metadata", help="Refresh submissions (profile, filings)")
    targets(cmd)
    cmd.add_argument("--all-filing-pages", action="store_true")
    json_flag(cmd)

    cmd = commands.add_parser("refresh-facts", help="Fetch companyfacts and normalize")
    targets(cmd)
    cmd.add_argument(
        "--force", action="store_true", help="Re-process even if the document is unchanged"
    )
    json_flag(cmd)

    cmd = commands.add_parser(
        "reprocess", help="Re-normalize stored raw facts with the current mapping (no network)"
    )
    targets(cmd, required=False)
    json_flag(cmd)

    cmd = commands.add_parser("status", help="Pipeline status from the database")
    cmd.add_argument("--cik", help="Show one company")
    cmd.add_argument("--limit", type=int, default=10, help="Recent runs to list (default 10)")
    json_flag(cmd)

    add_price_commands(groups)
    add_rate_commands(groups)
    add_demo_commands(groups)
    add_report_commands(groups)
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    settings: Settings | None = None,
    client: SecClient | None = None,
    stdout: TextIO | None = None,
    price_provider_factory: ProviderFactory | None = None,
    rate_provider_factory: RateProviderFactory | None = None,
) -> int:
    out = stdout or sys.stdout
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0) and EXIT_USAGE
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    try:
        engine = _engine(settings)
        factory = sessionmaker(bind=engine, expire_on_commit=False)
        if args.group == "prices":
            summaries = run_price_command(args, settings, factory, out, price_provider_factory)
            if summaries is None:
                return EXIT_SUCCEEDED
            report_price_runs(summaries, args.json, out)
            return _batch_exit({s.status for s in summaries})
        if args.group == "demo":
            return run_demo_command(args, factory, out)
        if args.group == "reports":
            return run_report_command(args, settings, factory, out)
        if args.group == "rates":
            rate_runs = run_rate_command(args, settings, factory, out, rate_provider_factory)
            if rate_runs is None:
                return EXIT_SUCCEEDED
            report_rate_runs(rate_runs, args.json, out)
            return _batch_exit({s.status for s in rate_runs})
        return _dispatch(args, settings, factory, client, out)
    except (ConfigurationProblem, SecConfigurationError, MarketDataConfigurationError) as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIGURATION
    except (PriceFileError, RateFileError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FAILED
    except (TickerResolutionError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_USAGE


def _batch_exit(statuses: set[str]) -> int:
    if statuses == {"succeeded"}:
        return EXIT_SUCCEEDED
    if statuses == {"failed"}:
        return EXIT_FAILED
    return EXIT_PARTIAL


def _engine(settings: Settings) -> Engine:
    engine = build_engine(settings)
    if engine is None:
        raise ConfigurationProblem("DATABASE_URL is not set.")
    return engine


def _dispatch(
    args: argparse.Namespace,
    settings: Settings,
    factory: sessionmaker[Session],
    client: SecClient | None,
    out: TextIO,
) -> int:
    command: str = args.command
    if command == "status":
        return _status(factory, args, out)
    if command == "resolve":
        return _resolve(factory, args.query, args.json, out)
    if command == "reprocess":
        pipeline = SecPipeline(factory, settings)
        ciks = _targets(pipeline, args, required=False)
        return _report(pipeline.reprocess(ciks or None), args.json, out)

    owned = client is None
    sec_client = client or SecClient(settings)  # raises SecConfigurationError without UA
    try:
        pipeline = SecPipeline(factory, settings, sec_client)
        if command == "refresh-tickers":
            return _report(pipeline.refresh_ticker_map(), args.json, out)
        requested: dict[str, str] = {}
        ciks = _targets(pipeline, args, required=True, requested=requested)
        if command == "ingest":
            summary = pipeline.ingest_companies(
                ciks,
                force=args.force,
                all_filing_pages=args.all_filing_pages,
                requested_tickers=requested,
            )
        elif command == "refresh-metadata":
            summary = pipeline.ingest_companies(
                ciks,
                run_type="metadata_refresh",
                facts_policy="skip",
                all_filing_pages=args.all_filing_pages,
                requested_tickers=requested,
            )
        else:
            summary = pipeline.ingest_companies(
                ciks,
                run_type="facts_refresh",
                refresh_metadata=False,
                facts_policy="always",
                force=args.force,
            )
        return _report(summary, args.json, out)
    finally:
        if owned:
            sec_client.close()


def _targets(
    pipeline: SecPipeline,
    args: argparse.Namespace,
    *,
    required: bool,
    requested: dict[str, str] | None = None,
) -> list[str]:
    ciks = [normalize_cik(c) for c in args.cik]
    tickers = list(args.ticker)
    if args.tickers_file is not None:
        for line in args.tickers_file.read_text().splitlines():
            entry = line.split("#", 1)[0].strip()
            if not entry:
                continue
            if entry.isdigit() or entry.upper().startswith("CIK"):
                ciks.append(normalize_cik(entry))
            else:
                tickers.append(entry)
    for ticker in tickers:
        cik = pipeline.resolve_ticker(ticker)
        ciks.append(cik)
        if requested is not None:
            requested[cik] = ticker.upper()
    unique = list(dict.fromkeys(ciks))
    if required and not unique:
        raise ValueError("Name at least one company with --cik, --ticker or --tickers-file.")
    return unique


def _report(summary: RunSummary, as_json: bool, out: TextIO) -> int:
    data = summary.as_dict()
    if as_json:
        out.write(json.dumps(data, indent=2, default=str) + "\n")
    else:
        c = data["counters"]
        out.write(
            f"Run {data['run_id']} ({data['run_type']}): {data['status'].upper()} in "
            f"{data['duration_seconds']}s\n"
            f"  companies {c['companies_processed']} (failed {c['companies_failed']}) · "
            f"filings {c['filings_processed']} · raw facts retrieved {c['raw_facts_retrieved']} "
            f"(new {c['raw_facts_inserted']}) · normalized new {c['normalized_facts_created']}\n"
            f"  skipped {c['records_skipped']} · validation warnings {c['validation_warnings']} · "
            f"validation failures {c['validation_failures']} · SEC requests {c['api_requests']}\n"
        )
        for company in data["companies"]:
            out.write(
                f"  {company['cik']}: {company['status']} (metadata {company['metadata']}, "
                f"facts {company['facts']}, {company['normalized_facts']} normalized)\n"
            )
            for error in company["errors"]:
                out.write(f"      ! {error}\n")
        if data["error_summary"] and not data["companies"]:
            out.write(f"  ! {data['error_summary']}\n")
    return _RUN_EXIT.get(summary.status, EXIT_FAILED)


def _resolve(factory: sessionmaker[Session], query: str, as_json: bool, out: TextIO) -> int:
    text = query.strip()
    with factory() as session:
        results: list[dict[str, Any]] = []
        try:
            cik = normalize_cik(text)
        except ValueError:
            cik = None
        pattern = f"%{text}%"
        companies = session.scalars(
            select(Company)
            .where(
                (Company.cik == cik)
                if cik
                else Company.name.ilike(pattern) | Company.tickers.contains([text.upper()])
            )
            .limit(20)
        ).all()
        results += [
            {"cik": c.cik, "name": c.name, "tickers": c.tickers, "registered": True}
            for c in companies
        ]
        entries = session.scalars(
            select(SecTickerMapEntry)
            .where(SecTickerMapEntry.is_current.is_(True))
            .where(
                (SecTickerMapEntry.cik == cik)
                if cik
                else (SecTickerMapEntry.ticker == text.upper())
                | SecTickerMapEntry.company_name.ilike(pattern)
            )
            .order_by(SecTickerMapEntry.company_name)
            .limit(20)
        ).all()
        registered = {r["cik"] for r in results}
        results += [
            {
                "cik": e.cik,
                "name": e.company_name,
                "tickers": [e.ticker],
                "exchange": e.exchange,
                "registered": e.cik in registered,
                "source": "sec_ticker_map",
            }
            for e in entries
        ]
    if as_json:
        out.write(json.dumps(results, indent=2) + "\n")
    elif not results:
        out.write(f"No company matches {text!r}. Refresh the ticker map or ingest by CIK.\n")
    else:
        for r in results:
            out.write(
                f"{r['cik']}  {r['name']}  {', '.join(r['tickers'])}"
                f"{'  [registered]' if r.get('registered') else ''}\n"
            )
    return EXIT_SUCCEEDED if results else EXIT_FAILED


def _status(factory: sessionmaker[Session], args: argparse.Namespace, out: TextIO) -> int:
    with factory() as session:
        source = session.scalars(select(DataSource).where(DataSource.code == "sec_edgar")).first()
        runs = session.scalars(
            select(IngestionRun)
            .where(IngestionRun.data_source_id == (source.id if source else None))
            .order_by(IngestionRun.started_at.desc())
            .limit(args.limit)
        ).all()
        counts = {
            "companies": session.scalar(select(func.count()).select_from(Company)) or 0,
            "filings": session.scalar(select(func.count()).select_from(SecFiling)) or 0,
            "raw_facts": session.scalar(select(func.count()).select_from(SecRawFact)) or 0,
            "normalized_facts": session.scalar(select(func.count()).select_from(NormalizedFact))
            or 0,
            "ticker_map_entries": session.scalar(
                select(func.count()).select_from(SecTickerMapEntry)
            )
            or 0,
        }
        company_info: dict[str, Any] | None = None
        if args.cik:
            company = session.get(Company, normalize_cik(args.cik))
            if company is None:
                raise ValueError(f"CIK {args.cik} is not registered.")
            company_info = {
                "cik": company.cik,
                "name": company.name,
                "last_ingestion_status": company.last_ingestion_status,
                "last_successful_ingestion_at": company.last_successful_ingestion_at,
                "metadata_retrieved_at": company.metadata_retrieved_at,
                "facts_retrieved_at": company.facts_retrieved_at,
                "normalization_version": company.normalization_version,
                "latest_period_end": company.latest_period_end,
            }
        data: dict[str, Any] = {
            "source_enabled": bool(source and source.enabled),
            "counts": counts,
            "company": company_info,
            "recent_runs": [
                {
                    "id": r.id,
                    "run_type": r.run_type,
                    "status": r.status,
                    "started_at": r.started_at,
                    "completed_at": r.completed_at,
                    "companies_processed": r.companies_processed,
                    "raw_facts_retrieved": r.raw_facts_retrieved,
                    "normalized_facts_created": r.normalized_facts_created,
                    "validation_failures": r.validation_failures,
                    "error_summary": r.error_summary,
                }
                for r in runs
            ],
        }
    if args.json:
        out.write(json.dumps(data, indent=2, default=str) + "\n")
    else:
        out.write(
            f"SEC EDGAR source: {'enabled' if data['source_enabled'] else 'disabled'}\n"
            + "".join(f"  {k.replace('_', ' ')}: {v}\n" for k, v in counts.items())
        )
        if company_info:
            out.write("".join(f"  {k}: {v}\n" for k, v in company_info.items()))
        if not runs:
            out.write("No ingestion runs recorded.\n")
        for r in data["recent_runs"]:
            out.write(
                f"  run {r['id']} {r['run_type']} {r['status']} started {r['started_at']}"
                f" companies={r['companies_processed']} raw={r['raw_facts_retrieved']}"
                f" normalized_new={r['normalized_facts_created']}"
                f" validation_failures={r['validation_failures']}\n"
            )
    return EXIT_SUCCEEDED


if __name__ == "__main__":
    raise SystemExit(main())
