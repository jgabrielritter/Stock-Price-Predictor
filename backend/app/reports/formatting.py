"""Display and machine forms of report values, shared by the renderers."""

from __future__ import annotations

import math
from datetime import date, datetime
from decimal import Decimal
from typing import TypeGuard

from app.reports.document import Cell, Column, Kind, Table, Value

NUMERIC_KINDS: frozenset[Kind] = frozenset(
    {"integer", "money", "money_millions", "per_share", "shares", "percent", "multiple", "number"}
)
# A text cell starting with one of these is read as a formula by spreadsheet programs.
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def kind_of(cell: Cell, column: Column) -> Kind:
    return cell.kind or column.kind


def is_number(value: Value) -> TypeGuard[Decimal | float | int]:
    return isinstance(value, Decimal | float | int) and not isinstance(value, bool)


def machine(value: Value) -> str:
    """The exact value as text: what the API returns, never rounded."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, float):
        return repr(value) if math.isfinite(value) else ""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def safe_text(text: str) -> str:
    """Neutralize spreadsheet formula injection in free text (owner notes, names)."""
    return "'" + text if text.startswith(FORMULA_PREFIXES) else text


def unit_of(cell: Cell, column: Column) -> str:
    kind = kind_of(cell, column)
    if kind in ("money", "money_millions"):
        return column.unit or ""
    if kind == "per_share":
        return f"{column.unit}/share" if column.unit else "per share"
    if kind == "shares":
        return "shares"
    if kind == "percent":
        return "fraction"
    if kind == "multiple":
        return "multiple"
    if kind == "number":
        return ""
    return ""


def _trim(text: str) -> str:
    return text.rstrip("0").rstrip(".") if "." in text else text


def display(cell: Cell, column: Column) -> str:
    """The value as a reader sees it (PDF, Excel notes). Missing values show their note."""
    value = cell.value
    if cell.withheld or value is None:
        return cell.note or ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        return value
    kind = kind_of(cell, column)
    number = float(value)
    if not math.isfinite(number):
        return ""
    if kind == "integer":
        return f"{number:,.0f}"
    if kind in ("money", "per_share"):
        return f"{number:,.2f}"
    if kind == "money_millions":
        return f"{number / 1_000_000:,.1f}"
    if kind == "shares":
        return f"{number:,.0f}" if number == int(number) else _trim(f"{number:,.6f}")
    if kind == "percent":
        return f"{number * 100:,.2f}%"
    if kind == "multiple":
        return f"{number:,.2f}x"
    if abs(number) >= 1000:
        return f"{number:,.2f}"
    return _trim(f"{number:.6f}") if number else "0"


def scale_notes(table: Table) -> list[str]:
    """Readers' notes on units that the display formats imply."""
    units = {
        c.unit or ""
        for row in table.rows
        for c, cell in zip(table.columns, row, strict=True)
        if kind_of(cell, c) == "money_millions" and cell.value is not None
    }
    if not units:
        return []
    names = ", ".join(sorted(u for u in units if u)) or "currency"
    return [f"Currency amounts in {names} millions. The CSV has the exact values."]
