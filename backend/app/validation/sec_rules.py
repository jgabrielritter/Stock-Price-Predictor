"""Data-quality rules for SEC ingestion. Pure functions producing validation records.

Two levels of status are used, deliberately:

* ``validation_results.status`` (``passed`` · ``warning`` · ``failed``) summarizes one check for
  one company in one run.
* Each normalized observation carries ``valid`` · ``warning`` · ``invalid``. The data-quality
  API adds ``unmapped`` (raw concepts with no mapping) and ``unavailable`` (standard metrics
  with no observation). Missing data is reported as unavailable, never as zero.

Rules never reject a value for being negative: losses, negative equity and net cash outflows
are legitimate.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Literal

from app.ingestion.sec.parsers import CompanyProfile, ParsedCompanyFacts, ParsedSubmissions, RawFact
from app.reference.sec_mappings import unit_kind_of
from app.transforms.sec_normalization import NormalizationResult

CheckStatus = Literal["passed", "warning", "failed"]
MAX_EXAMPLES = 10


@dataclass(frozen=True)
class ValidationRecord:
    validation_type: str
    status: CheckStatus
    affected_records: int
    message: str
    cik: str | None = None
    subject_type: str | None = None
    details: dict[str, Any] = field(default_factory=dict)


def validate_submissions(
    parsed: ParsedSubmissions, *, requested_ticker: str | None = None
) -> list[ValidationRecord]:
    cik = parsed.profile.cik
    records = [
        ValidationRecord(
            "filing_structure",
            "failed" if parsed.rejected_filings else "passed",
            parsed.rejected_filings,
            f"{parsed.rejected_filings} filing row(s) lacked a valid accession number, form or "
            "filing date and were not stored."
            if parsed.rejected_filings
            else f"{len(parsed.filings)} filing row(s) parsed.",
            cik=cik,
            subject_type="filing",
        )
    ]
    if requested_ticker is not None:
        records.append(validate_ticker_confirmation(parsed.profile, requested_ticker))
    return records


def validate_ticker_confirmation(profile: CompanyProfile, ticker: str) -> ValidationRecord:
    confirmed = ticker.upper() in {t.upper() for t in profile.tickers}
    return ValidationRecord(
        "ticker_cik_confirmation",
        "passed" if confirmed else "warning",
        0 if confirmed else 1,
        f"Ticker {ticker} is listed in the company's SEC submissions."
        if confirmed
        else f"Ticker {ticker} resolved to this CIK through the SEC ticker map, but the "
        "company's submissions do not list it as a current ticker.",
        cik=profile.cik,
        subject_type="company",
        details={"ticker": ticker, "submission_tickers": profile.tickers},
    )


def validate_companyfacts(
    parsed: ParsedCompanyFacts, known_accessions: Iterable[str]
) -> list[ValidationRecord]:
    cik = parsed.cik
    records: list[ValidationRecord] = []

    by_reason: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rejected in parsed.rejected:
        by_reason[rejected.reason].append(
            {
                "concept": f"{rejected.taxonomy}:{rejected.concept}",
                "unit": rejected.unit,
                "raw": rejected.raw,
            }
        )
    records.append(
        ValidationRecord(
            "raw_fact_structure",
            "failed" if parsed.rejected else "passed",
            len(parsed.rejected),
            f"{len(parsed.rejected)} fact(s) could not be stored in typed form (they remain in "
            "the stored source document)."
            if parsed.rejected
            else f"All {len(parsed.facts)} fact(s) parsed.",
            cik=cik,
            subject_type="raw_fact",
            details={
                "by_reason": {k: len(v) for k, v in by_reason.items()},
                "examples": [e for v in by_reason.values() for e in v][:MAX_EXAMPLES],
            },
        )
    )
    records.append(
        ValidationRecord(
            "duplicate_facts",
            "warning" if parsed.duplicates else "passed",
            parsed.duplicates,
            f"{parsed.duplicates} exact duplicate fact(s) in the document were stored once."
            if parsed.duplicates
            else "No exact duplicate facts.",
            cik=cik,
            subject_type="raw_fact",
        )
    )
    records.append(_same_filing_conflicts(cik, parsed.facts))

    unknown_units = Counter(f.unit for f in parsed.facts if unit_kind_of(f.unit) is None)
    records.append(
        ValidationRecord(
            "unrecognized_units",
            "warning" if unknown_units else "passed",
            sum(unknown_units.values()),
            "Some facts use units FinSight does not interpret; they are stored as reported "
            "and never normalized."
            if unknown_units
            else "Every fact uses a recognized unit (currency, currency per share, shares, pure).",
            cik=cik,
            subject_type="raw_fact",
            details={"units": dict(unknown_units.most_common(MAX_EXAMPLES))},
        )
    )

    known = set(known_accessions)
    missing = sorted({f.accession_number for f in parsed.facts} - known)
    records.append(
        ValidationRecord(
            "fact_filing_association",
            "passed",
            len(missing),
            f"{len(missing)} accession number(s) referenced by facts are not in the submissions "
            "filing list (older filings); filing records were created from the facts' form and "
            "filed date."
            if missing
            else "Every fact references a filing listed in the company's submissions.",
            cik=cik,
            subject_type="filing",
            details={"examples": missing[:MAX_EXAMPLES]},
        )
    )
    return records


def _same_filing_conflicts(cik: str, facts: Iterable[RawFact]) -> ValidationRecord:
    values: dict[tuple[str, str, str, Any, Any, str], set[Any]] = defaultdict(set)
    for f in facts:
        key = (f.taxonomy, f.concept, f.unit, f.period_start, f.period_end, f.accession_number)
        values[key].add(f.value)
    conflicts = [(k, v) for k, v in values.items() if len(v) > 1]
    return ValidationRecord(
        "duplicate_fact_conflict",
        "failed" if conflicts else "passed",
        len(conflicts),
        f"{len(conflicts)} concept/period combination(s) have different values within the same "
        "filing. All values are stored; none is selected for display."
        if conflicts
        else "No filing reports two different values for the same concept, unit and period.",
        cik=cik,
        subject_type="raw_fact",
        details={
            "examples": [
                {
                    "concept": f"{k[0]}:{k[1]}",
                    "unit": k[2],
                    "start": k[3].isoformat() if k[3] else None,
                    "end": k[4].isoformat(),
                    "accession_number": k[5],
                    "values": sorted(str(x) for x in v),
                }
                for k, v in conflicts[:MAX_EXAMPLES]
            ]
        },
    )


def validate_normalization(cik: str, result: NormalizationResult) -> list[ValidationRecord]:
    records: list[ValidationRecord] = []
    grouped: dict[str, list[Any]] = defaultdict(list)
    for issue in result.issues:
        grouped[issue.code].append(issue)
    for code, issues in sorted(grouped.items()):
        status: CheckStatus = "failed" if any(i.severity == "failed" for i in issues) else "warning"
        affected = sum(int(i.details.get("count", 1)) for i in issues)
        records.append(
            ValidationRecord(
                code,
                status,
                affected,
                issues[0].message
                if len(issues) == 1
                else f"{len(issues)} occurrence(s): {issues[0].message}",
                cik=cik,
                subject_type="normalized_fact",
                details={
                    "occurrences": [
                        {"metric": i.metric, "message": i.message, **i.details}
                        for i in issues[:MAX_EXAMPLES]
                    ]
                },
            )
        )
    statuses = Counter(o.validation_status for o in result.observations)
    records.append(
        ValidationRecord(
            "normalized_observations",
            "failed" if statuses["invalid"] else ("warning" if statuses["warning"] else "passed"),
            statuses["invalid"] + statuses["warning"],
            f"{len(result.observations)} normalized observation(s): {statuses['valid']} valid, "
            f"{statuses['warning']} with warnings, {statuses['invalid']} invalid.",
            cik=cik,
            subject_type="normalized_fact",
            details={
                "valid": statuses["valid"],
                "warning": statuses["warning"],
                "invalid": statuses["invalid"],
                "normalization_version": result.normalization_version,
                "fiscal_year_end": result.fiscal_year_end,
                "fiscal_year_end_source": result.fiscal_year_end_source,
            },
        )
    )
    return records
