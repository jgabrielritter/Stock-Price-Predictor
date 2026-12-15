"""The format-neutral report document.

A builder turns service results (the same objects the API returns) into a ``ReportDocument``;
the CSV, Excel and PDF renderers only lay it out. Values stay exact here (``Decimal`` as
returned by the services, floats for statistics and forecasts), so every format can be
reconciled with the API: CSV writes the machine value, Excel stores it as a number with a
display format, and the PDF shows it formatted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

# How a value is displayed. CSV ignores the kind (it writes the machine value); Excel maps it to
# a number format; the PDF formats it as text.
Kind = Literal[
    "text",
    "integer",
    "money",  # two decimals, in the column's currency
    "money_millions",  # shown in millions; stored exactly
    "per_share",
    "shares",
    "percent",  # a fraction: 0.1234 is 12.34%
    "multiple",  # 1.5 is 1.50x
    "number",  # a statistic or model value with no unit
    "date",
    "boolean",
]

Value = Decimal | float | int | str | date | datetime | bool | None


@dataclass(frozen=True)
class Cell:
    value: Value
    # Shown in place of a missing value, or beside it: "Unavailable: zero_denominator".
    note: str | None = None
    # Overrides the column's kind (statement rows mix currency, per-share and share counts).
    kind: Kind | None = None
    # True when a licence keeps the value out of exports. The value is then None.
    withheld: bool = False


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    kind: Kind = "text"
    unit: str | None = None  # e.g. "USD"; written to the CSV unit column


@dataclass
class Table:
    key: str  # stable machine name, e.g. "income_statement"; the CSV "table" column
    title: str
    columns: list[Column]
    rows: list[list[Cell]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    # Long series (daily performance, backtest records) are left out of the PDF; the PDF says
    # where to find them.
    in_pdf: bool = True
    appendix: bool = False

    def add(self, *values: Value | Cell) -> None:
        if len(values) != len(self.columns):
            raise ValueError(
                f"Table {self.key} has {len(self.columns)} columns; got {len(values)} values."
            )
        self.rows.append([v if isinstance(v, Cell) else Cell(v) for v in values])


@dataclass(frozen=True)
class SourceUse:
    """A data source a report used, and whether its raw values may be exported."""

    code: str
    name: str
    attribution: str | None
    license_summary: str | None
    user_provided: bool
    raw_values_allowed: bool
    reason: str | None  # why raw values are withheld, when they are


@dataclass
class ReportDocument:
    report_type: str
    title: str
    subtitle: str
    generated_at: datetime
    data_as_of: date | None
    methodology_version: str | None
    statement: str  # the standing disclaimer for this kind of report
    meta: list[tuple[str, str]]  # (label, value) pairs for the cover
    tables: list[Table] = field(default_factory=list)
    sources: list[SourceUse] = field(default_factory=list)
    methodology: list[tuple[str, str]] = field(default_factory=list)  # (topic, text)
    limitations: list[str] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)  # withheld values, omissions

    def table(self, key: str) -> Table:
        for t in self.all_tables():
            if t.key == key:
                return t
        raise KeyError(key)

    def appendix_tables(self) -> list[Table]:
        """Report details, sources, methodology, limitations and notices as tables, so every
        format carries the same appendix."""
        report = Table(
            "report",
            "Report",
            [Column("item", "Item"), Column("value", "Value")],
            appendix=True,
        )
        report.add("Report", self.title)
        report.add("Subject", self.subtitle)
        report.add("Report type", self.report_type)
        report.add("Generated at (UTC)", self.generated_at.strftime("%Y-%m-%d %H:%M:%S"))
        report.add("Data as of", self.data_as_of.isoformat() if self.data_as_of else "")
        report.add("Methodology version", self.methodology_version or "")
        for label, value in self.meta:
            report.add(label, value)
        report.add("Statement", self.statement)

        sources = Table(
            "sources",
            "Sources",
            [
                Column("code", "Code"),
                Column("name", "Source"),
                Column("attribution", "Attribution"),
                Column("user_provided", "User-provided", "boolean"),
                Column("raw_values_allowed", "Raw values may be exported", "boolean"),
                Column("license", "Licence summary"),
            ],
            appendix=True,
        )
        for s in self.sources:
            sources.add(
                s.code,
                s.name,
                s.attribution,
                s.user_provided,
                s.raw_values_allowed,
                Cell(s.license_summary, note=s.reason),
            )

        methodology = Table(
            "methodology",
            "Methodology",
            [Column("topic", "Topic"), Column("text", "Text")],
            appendix=True,
        )
        for topic, text in self.methodology:
            methodology.add(topic, text)

        limitations = Table(
            "limitations",
            "Limitations and notices",
            [Column("kind", "Kind"), Column("text", "Text")],
            appendix=True,
        )
        for text in self.notices:
            limitations.add("Notice", text)
        for text in self.limitations:
            limitations.add("Limitation", text)
        return [report, sources, methodology, limitations]

    def all_tables(self) -> list[Table]:
        return [*self.tables, *self.appendix_tables()]
