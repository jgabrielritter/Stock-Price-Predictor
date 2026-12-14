"""Prices supplied by the owner as a CSV file (data source ``price_csv_import``).

Format (header row required; column names are case-insensitive, spaces and hyphens count as
underscores; column order is free):

    date,open,high,low,close,adj_close,volume,dividend,split_ratio
    2024-01-02,187.15,188.44,183.89,185.64,184.94,82488700,,

* ``date`` (``YYYY-MM-DD``) and ``close`` are required. Every other column is optional, and an
  empty cell means "not supplied", never zero.
* Numbers are plain decimals (``185.64``): no thousands separators, currency symbols,
  exponents, ``NaN`` or ``Infinity``. ``volume`` is a whole number.
* ``dividend`` is cash per share with its ex-date on that row; ``split_ratio`` is new shares per
  old share (2 for a 2-for-1 split).
* Unknown columns, duplicate dates and malformed values reject the whole file, listing every
  problem with its line number. Nothing is silently dropped. Values that parse but are
  impossible (a negative price, high below low) are not format errors: the validation step
  excludes those rows and records why.

The currency is never guessed: the importer must state it.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from app.market_data.errors import PriceFileError
from app.market_data.provider import (
    CURRENCY_RE,
    SECURITY_TYPES,
    PriceBar,
    PriceFrame,
    normalize_symbol,
)

SOURCE_CODE = "price_csv_import"
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ROWS = 50_000

_COLUMN_ALIASES = {
    "date": "date",
    "open": "open",
    "high": "high",
    "low": "low",
    "close": "close",
    "adj_close": "adj_close",
    "adjclose": "adj_close",
    "adjusted_close": "adj_close",
    "volume": "volume",
    "dividend": "dividend",
    "split_ratio": "split_ratio",
}
_DECIMAL_RE = re.compile(r"^-?[0-9]+(\.[0-9]+)?$")
_INTEGER_RE = re.compile(r"^[0-9]+$")
_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_DECIMAL_COLUMNS = ("open", "high", "low", "close", "adj_close", "dividend", "split_ratio")


@dataclass(frozen=True)
class CsvImportRequest:
    symbol: str
    currency: str
    name: str | None = None
    exchange: str | None = None
    security_type: str | None = None


def _column_key(raw: str) -> str:
    return re.sub(r"[\s\-]+", "_", raw.strip().lower())


def _parse_decimal(value: str) -> Decimal | None:
    if not _DECIMAL_RE.match(value):
        return None
    try:
        return Decimal(value)
    except InvalidOperation:  # pragma: no cover - the pattern already excludes these
        return None


def parse_price_csv(content: str | bytes, request: CsvImportRequest) -> PriceFrame:
    """Parse a price file. Raises ``PriceFileError`` listing every problem, or ``ValueError``
    for a bad symbol, currency or security type."""
    symbol = normalize_symbol(request.symbol)
    currency = request.currency.strip().upper()
    if not CURRENCY_RE.match(currency):
        raise ValueError("Currency must be a three-letter ISO code such as USD.")
    if request.security_type is not None and request.security_type not in SECURITY_TYPES:
        raise ValueError(f"Security type must be one of: {', '.join(SECURITY_TYPES)}.")

    if isinstance(content, bytes):
        if len(content) > MAX_FILE_BYTES:
            raise PriceFileError([f"the file is larger than {MAX_FILE_BYTES // 1024 // 1024} MB"])
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise PriceFileError(["the file is not UTF-8 text"]) from None
    else:
        if len(content.encode("utf-8")) > MAX_FILE_BYTES:
            raise PriceFileError([f"the file is larger than {MAX_FILE_BYTES // 1024 // 1024} MB"])
        text = content.removeprefix("﻿")

    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration:
        raise PriceFileError(["the file is empty"]) from None
    except csv.Error as exc:
        raise PriceFileError([f"line 1: {exc}"]) from None

    problems: list[str] = []
    columns: list[str] = []
    for raw in header:
        key = _COLUMN_ALIASES.get(_column_key(raw))
        if key is None:
            problems.append(f"line 1: unknown column {raw.strip()!r}")
        elif key in columns:
            problems.append(f"line 1: column {key!r} appears more than once")
        columns.append(key or "")
    for required in ("date", "close"):
        if required not in columns:
            problems.append(f"line 1: required column {required!r} is missing")
    if problems:
        raise PriceFileError(problems)

    bars: list[PriceBar] = []
    seen: dict[date, int] = {}
    try:
        for row in reader:
            line = reader.line_num
            if not any(cell.strip() for cell in row):
                continue
            if len(bars) >= MAX_ROWS:
                problems.append(f"the file has more than {MAX_ROWS} rows")
                break
            if len(row) != len(columns):
                problems.append(f"line {line}: expected {len(columns)} values, found {len(row)}")
                continue
            values = {key: cell.strip() for key, cell in zip(columns, row, strict=True) if key}
            bar = _parse_row(values, line, problems)
            if bar is None:
                continue
            if bar.price_date in seen:
                problems.append(
                    f"line {line}: date {bar.price_date.isoformat()} already appears on line "
                    f"{seen[bar.price_date]}"
                )
                continue
            seen[bar.price_date] = line
            bars.append(bar)
    except csv.Error as exc:
        problems.append(f"line {reader.line_num}: {exc}")
    if not bars and not problems:
        problems.append("the file has a header but no price rows")
    if problems:
        raise PriceFileError(problems)

    bars.sort(key=lambda bar: bar.price_date)
    return PriceFrame(
        symbol=symbol,
        currency=currency,
        bars=bars,
        name=(request.name or "").strip() or None,
        exchange=(request.exchange or "").strip() or None,
        security_type=request.security_type,
    )


def _parse_row(values: dict[str, str], line: int, problems: list[str]) -> PriceBar | None:
    before = len(problems)
    raw_date = values.get("date", "")
    price_date: date | None = None
    if not _DATE_RE.match(raw_date):
        problems.append(f"line {line}: date {raw_date!r} is not YYYY-MM-DD")
    else:
        try:
            price_date = date.fromisoformat(raw_date)
        except ValueError:
            problems.append(f"line {line}: date {raw_date!r} does not exist")

    parsed: dict[str, Decimal | None] = {}
    for column in _DECIMAL_COLUMNS:
        raw = values.get(column, "")
        if raw == "":
            if column == "close":
                problems.append(f"line {line}: close is empty")
            parsed[column] = None
            continue
        number = _parse_decimal(raw)
        if number is None:
            problems.append(f"line {line}: {column} {raw!r} is not a plain decimal number")
        parsed[column] = number

    volume: int | None = None
    raw_volume = values.get("volume", "")
    if raw_volume:
        if _INTEGER_RE.match(raw_volume):
            volume = int(raw_volume)
        else:
            problems.append(f"line {line}: volume {raw_volume!r} is not a whole number")

    close = parsed["close"]
    if len(problems) > before or price_date is None or close is None:
        return None
    return PriceBar(
        price_date=price_date,
        open=parsed["open"],
        high=parsed["high"],
        low=parsed["low"],
        close=close,
        adj_close=parsed["adj_close"],
        volume=volume,
        dividend=parsed["dividend"],
        split_ratio=parsed["split_ratio"],
    )


class CsvPriceProvider:
    """A parsed price file presented through the provider protocol."""

    source_code = SOURCE_CODE

    def __init__(self, frame: PriceFrame) -> None:
        self._frame = frame

    def daily_prices(self, symbol: str, start: date | None, end: date | None) -> PriceFrame:
        if normalize_symbol(symbol) != self._frame.symbol:
            raise ValueError("This price file was loaded for a different symbol.")
        bars = [
            bar
            for bar in self._frame.bars
            if (start is None or bar.price_date >= start) and (end is None or bar.price_date <= end)
        ]
        return PriceFrame(
            symbol=self._frame.symbol,
            currency=self._frame.currency,
            bars=bars,
            name=self._frame.name,
            exchange=self._frame.exchange,
            security_type=self._frame.security_type,
        )
