"""``python -m app.cli demo …``: the demo portfolio of a shared deployment."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, date, datetime
from typing import Any, TextIO

from sqlalchemy.orm import Session, sessionmaker

from app.demo import seed as demo
from app.demo.synthetic import default_end


def add_demo_commands(groups: Any) -> None:
    parser = groups.add_parser(
        "demo",
        help="The read-only demo portfolio a shared deployment shows (synthetic prices)",
        description=demo.__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    commands = parser.add_subparsers(dest="command", required=True)
    cmd = commands.add_parser(
        "seed", help="Generate synthetic DEMO-* prices and build the demo portfolio"
    )
    cmd.add_argument(
        "--end",
        type=date.fromisoformat,
        help="Last generated day (default: the last weekday before today)",
    )
    cmd.add_argument("--replace", action="store_true", help="Rebuild an existing demo")
    cmd.add_argument("--json", action="store_true")
    cmd = commands.add_parser("status", help="What the demo holds")
    cmd.add_argument("--json", action="store_true")
    cmd = commands.add_parser(
        "remove", help="Delete the demo portfolio, its synthetic prices and unused DEMO-* rows"
    )
    cmd.add_argument("--json", action="store_true")


def _print(title: str, result: demo.DemoStatus, as_json: bool, out: TextIO) -> None:
    if as_json:
        out.write(json.dumps(result.as_dict(), sort_keys=True) + "\n")
        return
    out.write(f"{title}\n")
    out.write(
        f"  synthetic demo prices: {result.demo_prices}"
        + (f" ({result.first_date} to {result.last_date})" if result.first_date else "")
        + "\n"
    )
    out.write(f"  demo securities: {', '.join(result.securities) or 'none'}\n")
    names = ", ".join(f"#{p['id']} {p['name']}" for p in result.portfolios)
    out.write(f"  demo portfolios: {names or 'none'}\n")
    out.write(f"  SEC companies ingested: {result.companies}\n")


def run_demo_command(args: argparse.Namespace, factory: sessionmaker[Session], out: TextIO) -> int:
    """Returns the exit code: 0 done, 1 refused or failed (nothing changed)."""
    try:
        if args.command == "seed":
            end = args.end or default_end(datetime.now(UTC).date())
            _print(
                "Demo seeded (SYNTHETIC)",
                demo.seed(factory, end=end, replace=args.replace),
                args.json,
                out,
            )
        elif args.command == "remove":
            _print("Removed", demo.remove(factory), args.json, out)
        else:
            _print("Demo status", demo.status(factory), args.json, out)
    except demo.DemoError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0
