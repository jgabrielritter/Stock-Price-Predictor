"""Which raw values a report may contain.

Every data source records ``redistribution_allowed`` in its configuration. Owner decision for
Phase 7: an export may contain raw values from a source that allows redistribution (SEC EDGAR)
or that the owner supplied (CSV imports of prices and rates, labelled user-provided). Raw values
from a licensed provider that forbids redistribution (Tiingo prices, FRED rates) are left out,
and the report says which and why. Figures FinSight derives from them (returns, market values,
risk measures) are included with the source's attribution.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.data_source import DataSource
from app.reports.document import Cell, Kind, SourceUse, Value


def _source_use(source: DataSource) -> SourceUse:
    config = source.configuration or {}
    user_provided = bool(config.get("user_provided", False))
    redistributable = bool(config.get("redistribution_allowed", False))
    allowed = redistributable or user_provided
    reason = None
    if not allowed:
        reason = (
            f"Raw values from {source.source_name} are left out of exports: its licence does "
            "not allow redistribution. Figures derived from them are included with attribution."
        )
    return SourceUse(
        code=source.code,
        name=source.source_name,
        attribution=config.get("attribution"),
        license_summary=config.get("license_summary"),
        user_provided=user_provided,
        raw_values_allowed=allowed,
        reason=reason,
    )


@dataclass
class ExportPolicy:
    sources: dict[str, SourceUse]
    used: dict[str, SourceUse] = field(default_factory=dict)
    withheld: dict[str, int] = field(default_factory=dict)  # source code -> values left out

    def use(self, code: str | None) -> SourceUse | None:
        """Record that the report relies on a source (for its sources appendix)."""
        if code is None:
            return None
        source = self.sources.get(code)
        if source is None:
            # A source missing from the registry: treat it as not redistributable.
            source = SourceUse(code, code, None, None, False, False, f"Unknown source {code}.")
            self.sources[code] = source
        self.used.setdefault(code, source)
        return source

    def raw(self, value: Value, source_code: str | None, kind: Kind | None = None) -> Cell:
        """A raw value from a data source: the value itself, or a withheld cell."""
        source = self.use(source_code)
        if value is None or source is None or source.raw_values_allowed:
            return Cell(value, kind=kind)
        self.withheld[source.code] = self.withheld.get(source.code, 0) + 1
        return Cell(None, note=f"Withheld ({source.name} licence)", kind=kind, withheld=True)

    def notices(self) -> list[str]:
        notes = []
        for code, count in sorted(self.withheld.items()):
            source = self.sources[code]
            notes.append(f"{count} raw value(s) withheld. {source.reason}")
        return notes

    def used_sources(self) -> list[SourceUse]:
        return [self.used[code] for code in sorted(self.used)]


def load_policy(session: Session) -> ExportPolicy:
    sources = session.scalars(select(DataSource).order_by(DataSource.code))
    return ExportPolicy({s.code: _source_use(s) for s in sources})
