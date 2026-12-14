"""A rate series supplied by the owner as a CSV file (data source ``rate_csv_import``).

Format (header row required; column names are case-insensitive):

    date,value
    2024-01-02,5.24
    2024-01-15,

* Exactly two columns. The date column is ``date`` or ``observation_date``; the value column is
  ``value``, ``rate``, ``value_percent`` or the series code itself, so a CSV downloaded from
  the FRED website (``observation_date,DTB3``) imports unchanged.
* Values are percent per year as plain decimals (``5.24`` means 5.24 %), not fractions. An empty
  cell or ``.`` means the source has no value for that date: it is counted and not stored,
  never treated as zero.
* Unknown columns, duplicate dates and malformed values reject the whole file, listing every
  problem with its line number. Values that parse but are implausible (outside -5 % to 30 %)
  are not format errors: the validation step excludes them and records why.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date
from decimal import Decimal

from app.reference_rates.errors import RateFileError
from app.reference_rates.provider import RateFrame, RateObservation, normalize_series

SOURCE_CODE = "rate_csv_import"
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ROWS = 50_000

_DATE_COLUMNS = frozenset({"date", "observation_date"})
_VALUE_COLUMNS = frozenset({"value", "rate", "value_percent"})
_DECIMAL_RE = re.compile(r"^-?[0-9]+(\.[0-9]+)?$")
_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_MISSING = frozenset({"", "."})


def _column_key(raw: str) -> str:
    return re.sub(r"[\s\-]+", "_", raw.strip().lower())


def _decode(content: str | bytes) -> str:
    too_large = f"the file is larger than {MAX_FILE_BYTES // 1024 // 1024} MB"
    if isinstance(content, bytes):
        if len(content) > MAX_FILE_BYTES:
            raise RateFileError([too_large])
        try:
            return content.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise RateFileError(["the file is not UTF-8 text"]) from None
    if len(content.encode("utf-8")) > MAX_FILE_BYTES:
        raise RateFileError([too_large])
    return content.removeprefix("﻿")


def parse_rate_csv(content: str | bytes, series: str) -> RateFrame:
    """Parse a rate file. Raises ``RateFileError`` listing every problem, or ``ValueError`` for
    a bad series code."""
    series_code = normalize_series(series)
    reader = csv.reader(io.StringIO(_decode(content)))
    try:
        header = next(reader)
    except StopIteration:
        raise RateFileError(["the file is empty"]) from None
    except csv.Error as exc:
        raise RateFileError([f"line 1: {exc}"]) from None

    problems: list[str] = []
    value_names = _VALUE_COLUMNS | {series_code.lower()}
    roles: list[str] = []
    for raw in header:
        key = _column_key(raw)
        role = "date" if key in _DATE_COLUMNS else "value" if key in value_names else None
        if role is None:
            problems.append(f"line 1: unknown column {raw.strip()!r}")
        elif role in roles:
            problems.append(f"line 1: more than one {role} column")
        roles.append(role or "")
    for required in ("date", "value"):
        if required not in roles:
            problems.append(f"line 1: a {required} column is required")
    if problems:
        raise RateFileError(problems)

    observations: list[RateObservation] = []
    seen: dict[date, int] = {}
    try:
        for row in reader:
            line = reader.line_num
            if not any(cell.strip() for cell in row):
                continue
            if len(observations) >= MAX_ROWS:
                problems.append(f"the file has more than {MAX_ROWS} rows")
                break
            if len(row) != len(roles):
                problems.append(f"line {line}: expected {len(roles)} values, found {len(row)}")
                continue
            cells = {role: cell.strip() for role, cell in zip(roles, row, strict=True)}
            observation = _parse_row(cells["date"], cells["value"], line, problems)
            if observation is None:
                continue
            if observation.obs_date in seen:
                problems.append(
                    f"line {line}: date {observation.obs_date.isoformat()} already appears on "
                    f"line {seen[observation.obs_date]}"
                )
                continue
            seen[observation.obs_date] = line
            observations.append(observation)
    except csv.Error as exc:
        problems.append(f"line {reader.line_num}: {exc}")
    if not observations and not problems:
        problems.append("the file has a header but no rate rows")
    if problems:
        raise RateFileError(problems)
    observations.sort(key=lambda o: o.obs_date)
    return RateFrame(series_code=series_code, observations=observations)


def _parse_row(
    raw_date: str, raw_value: str, line: int, problems: list[str]
) -> RateObservation | None:
    before = len(problems)
    obs_date: date | None = None
    if not _DATE_RE.match(raw_date):
        problems.append(f"line {line}: date {raw_date!r} is not YYYY-MM-DD")
    else:
        try:
            obs_date = date.fromisoformat(raw_date)
        except ValueError:
            problems.append(f"line {line}: date {raw_date!r} does not exist")
    value: Decimal | None = None
    if raw_value not in _MISSING:
        if _DECIMAL_RE.match(raw_value):
            value = Decimal(raw_value)
        else:
            problems.append(f"line {line}: value {raw_value!r} is not a plain decimal number")
    if len(problems) > before or obs_date is None:
        return None
    return RateObservation(obs_date=obs_date, value_percent=value)


class CsvRateProvider:
    """A parsed rate file presented through the provider protocol."""

    source_code = SOURCE_CODE

    def __init__(self, frame: RateFrame) -> None:
        self._frame = frame

    def observations(self, series: str, start: date | None, end: date | None) -> RateFrame:
        if normalize_series(series) != self._frame.series_code:
            raise ValueError("This rate file was loaded for a different series.")
        return RateFrame(
            series_code=self._frame.series_code,
            observations=[
                o
                for o in self._frame.observations
                if (start is None or o.obs_date >= start) and (end is None or o.obs_date <= end)
            ],
        )
