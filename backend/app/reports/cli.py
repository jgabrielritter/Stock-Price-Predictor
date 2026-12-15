"""``python -m app.cli reports …``: housekeeping for stored report files."""

from __future__ import annotations

import argparse
import json
from typing import Any, TextIO

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.services.reports import prune_reports


def add_report_commands(groups: Any) -> None:
    parser = groups.add_parser("reports", help="Stored report files")
    commands = parser.add_subparsers(dest="command", required=True)
    cmd = commands.add_parser("prune", help="Delete stored reports older than the retention period")
    cmd.add_argument(
        "--older-than-days",
        type=int,
        help="Default: REPORT_RETENTION_DAYS (30). Must be 1 or more.",
    )
    cmd.add_argument("--json", action="store_true")


def run_report_command(
    args: argparse.Namespace, settings: Settings, factory: sessionmaker[Session], out: TextIO
) -> int:
    """Returns the exit code: 0 done, 2 if there is no retention period to apply."""
    days = (
        args.older_than_days
        if args.older_than_days is not None
        else (settings.report_retention_days)
    )
    if days < 1:
        raise ValueError(
            "No retention period: pass --older-than-days N (1 or more), or set "
            "REPORT_RETENTION_DAYS. REPORT_RETENTION_DAYS=0 keeps reports."
        )
    with factory.begin() as session:
        deleted = prune_reports(session, days)
    if args.json:
        out.write(json.dumps({"deleted": deleted, "older_than_days": days}) + "\n")
    else:
        out.write(f"Deleted {deleted} stored report(s) older than {days} day(s).\n")
    return 0
