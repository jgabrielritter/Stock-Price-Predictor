"""Parse SEC EDGAR JSON documents into typed records. Pure functions, no I/O.

Values are kept exactly as published: numbers arrive as ``Decimal`` (see ``client.decode_json``)
and are never rounded, scaled or sign-flipped here. Records that cannot be represented (missing
end date, unparseable value, malformed accession number) are returned as rejections with a
reason; the original document is stored separately, so nothing is lost.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

ACCESSION_PATTERN = re.compile(r"^\d{10}-\d{2}-\d{6}$")
_CIK_INPUT = re.compile(r"^(?:CIK)?0*(\d{1,10})$", re.IGNORECASE)
TICKER_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,14}$")

# Keys of a companyfacts fact object that map to typed columns. Anything else is kept in
# ``extra`` so that no published attribute is discarded.
_KNOWN_FACT_KEYS = frozenset({"start", "end", "val", "accn", "fy", "fp", "form", "filed", "frame"})


class ParseError(ValueError):
    """A document lacks the structure required to parse it at all."""


def normalize_cik(value: str | int) -> str:
    """Return the 10-digit zero-padded CIK. Accepts '320193', 320193, 'CIK0000320193'."""
    text = str(value).strip()
    match = _CIK_INPUT.match(text)
    if match is None or len(text.lstrip("CIKcik")) > 10 or int(match.group(1)) == 0:
        raise ValueError(f"Not a valid SEC CIK: {value!r}")
    return match.group(1).zfill(10)


def is_valid_accession(value: object) -> bool:
    return isinstance(value, str) and ACCESSION_PATTERN.match(value) is not None


def _date(value: object) -> date | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _str(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _int(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(Decimal(str(value)))
    except (InvalidOperation, ValueError):
        return None


def _bool_flag(value: object) -> bool | None:
    if value is None or value == "":
        return None
    return str(value) in {"1", "true", "True"}


def canonical_decimal(value: Decimal) -> str:
    """Canonical text for a number, so 1.50 and 1.5 hash identically."""
    normalized = value.normalize()
    text = format(normalized, "f")
    return "0" if text in {"-0", "0"} else text


# --------------------------------------------------------------------------- tickers


@dataclass(frozen=True)
class TickerRecord:
    cik: str
    name: str
    ticker: str
    exchange: str | None


def parse_company_tickers_exchange(data: Any) -> tuple[list[TickerRecord], int]:
    """Parse ``company_tickers_exchange.json``. Returns (records, rejected_count)."""
    if not isinstance(data, Mapping) or "fields" not in data or "data" not in data:
        raise ParseError("company_tickers_exchange: expected an object with fields and data")
    fields = [str(f) for f in data["fields"]]
    try:
        idx = {name: fields.index(name) for name in ("cik", "name", "ticker", "exchange")}
    except ValueError as exc:
        raise ParseError(f"company_tickers_exchange: unexpected fields {fields}") from exc
    records: list[TickerRecord] = []
    rejected = 0
    seen: set[tuple[str, str, str | None]] = set()
    for row in data["data"]:
        try:
            cik = normalize_cik(str(row[idx["cik"]]))
            ticker = str(row[idx["ticker"]]).strip().upper()
            name = str(row[idx["name"]]).strip()
        except (ValueError, IndexError, TypeError):
            rejected += 1
            continue
        if not TICKER_PATTERN.match(ticker) or not name:
            rejected += 1
            continue
        exchange = _str(row[idx["exchange"]])
        key = (cik, ticker, exchange)
        if key in seen:
            continue
        seen.add(key)
        records.append(TickerRecord(cik=cik, name=name, ticker=ticker, exchange=exchange))
    return records, rejected


# --------------------------------------------------------------------------- submissions


@dataclass(frozen=True)
class FormerName:
    name: str
    valid_from: date | None
    valid_to: date | None


@dataclass(frozen=True)
class CompanyProfile:
    cik: str
    name: str
    entity_type: str | None
    sic_code: str | None
    sic_description: str | None
    fiscal_year_end: str | None
    state_of_incorporation: str | None
    tickers: list[str]
    exchanges: list[str | None]
    former_names: list[FormerName]
    metadata: dict[str, Any]


@dataclass(frozen=True)
class FilingRecord:
    accession_number: str
    form: str
    filing_date: date
    report_date: date | None
    acceptance_datetime: datetime | None
    primary_document: str | None
    primary_document_description: str | None
    is_xbrl: bool | None
    is_inline_xbrl: bool | None
    metadata: dict[str, Any]

    @property
    def is_amendment(self) -> bool:
        return self.form.endswith("/A")


@dataclass
class ParsedSubmissions:
    profile: CompanyProfile
    filings: list[FilingRecord]
    additional_pages: list[str]
    rejected_filings: int = 0


_PROFILE_METADATA_KEYS = (
    "category",
    "ein",
    "description",
    "website",
    "investorWebsite",
    "phone",
    "flags",
    "stateOfIncorporationDescription",
    "ownerOrg",
    "insiderTransactionForOwnerExists",
    "insiderTransactionForIssuerExists",
)


def parse_submissions(data: Any, expected_cik: str) -> ParsedSubmissions:
    if not isinstance(data, Mapping):
        raise ParseError("submissions: expected a JSON object")
    try:
        cik = normalize_cik(str(data.get("cik", "")))
    except ValueError as exc:
        raise ParseError("submissions: missing or invalid cik") from exc
    if cik != expected_cik:
        raise ParseError(f"submissions: CIK {cik} does not match requested {expected_cik}")
    name = _str(data.get("name"))
    if name is None:
        raise ParseError("submissions: missing company name")

    tickers_raw = data.get("tickers") or []
    exchanges_raw = data.get("exchanges") or []
    tickers = [str(t).strip().upper() for t in tickers_raw if _str(t)]
    exchanges: list[str | None] = [_str(e) for e in exchanges_raw]
    former = [
        FormerName(
            name=str(item.get("name", "")).strip(),
            valid_from=_date(str(item.get("from", ""))[:10]),
            valid_to=_date(str(item.get("to", ""))[:10]),
        )
        for item in (data.get("formerNames") or [])
        if isinstance(item, Mapping) and _str(item.get("name"))
    ]
    metadata = {key: data[key] for key in _PROFILE_METADATA_KEYS if data.get(key) not in (None, "")}
    profile = CompanyProfile(
        cik=cik,
        name=name,
        entity_type=_str(data.get("entityType")),
        sic_code=_str(data.get("sic")),
        sic_description=_str(data.get("sicDescription")),
        fiscal_year_end=_fiscal_year_end(data.get("fiscalYearEnd")),
        state_of_incorporation=_str(data.get("stateOfIncorporation")),
        tickers=tickers,
        exchanges=exchanges,
        former_names=former,
        metadata=_jsonable(metadata),
    )
    filings_section = data.get("filings") or {}
    recent = filings_section.get("recent") or {}
    filings, rejected = parse_filing_columns(recent)
    pages = [
        str(item["name"])
        for item in (filings_section.get("files") or [])
        if isinstance(item, Mapping)
        and re.match(r"^CIK\d{10}-submissions-\d{3}\.json$", str(item.get("name", "")))
    ]
    return ParsedSubmissions(
        profile=profile, filings=filings, additional_pages=pages, rejected_filings=rejected
    )


def _fiscal_year_end(value: object) -> str | None:
    text = _str(value)
    if text is None or not re.match(r"^\d{4}$", text):
        return None
    month, day = int(text[:2]), int(text[2:])
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    return text


def parse_filing_columns(columns: Mapping[str, Any]) -> tuple[list[FilingRecord], int]:
    """Parse the column-oriented filing arrays used by submissions (recent and pages)."""
    accessions = columns.get("accessionNumber") or []
    filings: list[FilingRecord] = []
    rejected = 0

    def col(name: str, i: int) -> object:
        values = columns.get(name)
        if not isinstance(values, list) or i >= len(values):
            return None
        return values[i]

    for i, accession in enumerate(accessions):
        form = _str(col("form", i))
        filing_date = _date(col("filingDate", i))
        if not is_valid_accession(accession) or form is None or filing_date is None:
            rejected += 1
            continue
        metadata = {
            key: col(key, i)
            for key in ("act", "fileNumber", "filmNumber", "items", "size", "core_type")
            if col(key, i) not in (None, "")
        }
        filings.append(
            FilingRecord(
                accession_number=str(accession),
                form=form,
                filing_date=filing_date,
                report_date=_date(col("reportDate", i)),
                acceptance_datetime=_datetime(col("acceptanceDateTime", i)),
                primary_document=_str(col("primaryDocument", i)),
                primary_document_description=_str(col("primaryDocDescription", i)),
                is_xbrl=_bool_flag(col("isXBRL", i)),
                is_inline_xbrl=_bool_flag(col("isInlineXBRL", i)),
                metadata=_jsonable(metadata),
            )
        )
    return filings, rejected


# --------------------------------------------------------------------------- companyfacts


@dataclass(frozen=True)
class ConceptInfo:
    taxonomy: str
    concept: str
    label: str | None
    description: str | None


@dataclass(frozen=True)
class RawFact:
    cik: str
    taxonomy: str
    concept: str
    unit: str
    value: Decimal
    period_start: date | None
    period_end: date
    fiscal_year: int | None
    fiscal_period: str | None
    form: str
    filed_date: date
    accession_number: str
    frame: str | None
    extra: dict[str, Any] | None

    @property
    def period_type(self) -> str:
        return "instant" if self.period_start is None else "duration"

    @property
    def fact_key(self) -> str:
        return fact_key(
            self.cik,
            self.taxonomy,
            self.concept,
            self.unit,
            self.period_start,
            self.period_end,
            self.accession_number,
            self.value,
        )


def fact_key(
    cik: str,
    taxonomy: str,
    concept: str,
    unit: str,
    start: date | None,
    end: date,
    accession_number: str,
    value: Decimal,
) -> str:
    """Deterministic identity of a published fact (excludes SEC's mutable ``frame``)."""
    parts = [
        cik,
        taxonomy,
        concept,
        unit,
        start.isoformat() if start else "",
        end.isoformat(),
        accession_number,
        canonical_decimal(value),
    ]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


@dataclass(frozen=True)
class RejectedFact:
    taxonomy: str
    concept: str
    unit: str
    reason: str
    raw: dict[str, Any]


@dataclass
class ParsedCompanyFacts:
    cik: str
    entity_name: str | None
    concepts: list[ConceptInfo]
    facts: list[RawFact]
    rejected: list[RejectedFact] = field(default_factory=list)
    duplicates: int = 0

    @property
    def taxonomies(self) -> list[str]:
        return sorted({c.taxonomy for c in self.concepts})


def parse_companyfacts(data: Any, expected_cik: str) -> ParsedCompanyFacts:
    if not isinstance(data, Mapping):
        raise ParseError("companyfacts: expected a JSON object")
    try:
        cik = normalize_cik(str(data.get("cik", "")))
    except ValueError as exc:
        raise ParseError("companyfacts: missing or invalid cik") from exc
    if cik != expected_cik:
        raise ParseError(f"companyfacts: CIK {cik} does not match requested {expected_cik}")
    facts_section = data.get("facts")
    if not isinstance(facts_section, Mapping):
        raise ParseError("companyfacts: missing facts object")

    result = ParsedCompanyFacts(
        cik=cik, entity_name=_str(data.get("entityName")), concepts=[], facts=[]
    )
    seen: set[str] = set()
    for taxonomy, concepts in facts_section.items():
        if not isinstance(concepts, Mapping):
            continue
        for concept, body in concepts.items():
            if not isinstance(body, Mapping):
                continue
            result.concepts.append(
                ConceptInfo(
                    taxonomy=str(taxonomy),
                    concept=str(concept),
                    label=_str(body.get("label")),
                    description=_str(body.get("description")),
                )
            )
            units = body.get("units")
            if not isinstance(units, Mapping):
                continue
            for unit, items in units.items():
                for item in _iter_dicts(items):
                    fact, reason = _parse_fact(cik, str(taxonomy), str(concept), str(unit), item)
                    if fact is None:
                        result.rejected.append(
                            RejectedFact(
                                str(taxonomy),
                                str(concept),
                                str(unit),
                                reason,
                                _jsonable(dict(item)),
                            )
                        )
                        continue
                    key = fact.fact_key
                    if key in seen:
                        result.duplicates += 1
                        continue
                    seen.add(key)
                    result.facts.append(fact)
    return result


def _iter_dicts(items: object) -> Iterator[Mapping[str, Any]]:
    if isinstance(items, list):
        for item in items:
            if isinstance(item, Mapping):
                yield item


def _parse_fact(
    cik: str, taxonomy: str, concept: str, unit: str, item: Mapping[str, Any]
) -> tuple[RawFact | None, str]:
    if not unit.strip():
        return None, "missing_unit"
    end = _date(item.get("end"))
    if end is None:
        return None, "invalid_end_date"
    start = None
    if item.get("start") not in (None, ""):
        start = _date(item.get("start"))
        if start is None:
            return None, "invalid_start_date"
        if start > end:
            return None, "start_after_end"
    raw_value = item.get("val")
    if raw_value is None or isinstance(raw_value, bool):
        return None, "missing_value"
    try:
        value = raw_value if isinstance(raw_value, Decimal) else Decimal(str(raw_value))
    except InvalidOperation:
        return None, "unparseable_value"
    if not value.is_finite():
        return None, "unparseable_value"
    accession = item.get("accn")
    if not is_valid_accession(accession):
        return None, "invalid_accession_number"
    form = _str(item.get("form"))
    if form is None:
        return None, "missing_form"
    filed = _date(item.get("filed"))
    if filed is None:
        return None, "invalid_filed_date"
    extra = {k: v for k, v in item.items() if k not in _KNOWN_FACT_KEYS}
    return (
        RawFact(
            cik=cik,
            taxonomy=taxonomy,
            concept=concept,
            unit=unit,
            value=value,
            period_start=start,
            period_end=end,
            fiscal_year=_int(item.get("fy")),
            fiscal_period=_str(item.get("fp")),
            form=form,
            filed_date=filed,
            accession_number=str(accession),
            frame=_str(item.get("frame")),
            extra=_jsonable(extra) if extra else None,
        ),
        "",
    )


def _jsonable(value: Any) -> Any:
    """Convert Decimals (from exact JSON parsing) to JSON-safe values for JSONB columns."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else str(value)
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value]
    return value


def unique(values: Iterable[str]) -> list[str]:
    seen: dict[str, None] = {}
    for value in values:
        seen.setdefault(value, None)
    return list(seen)
