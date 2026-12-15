"""Report builders: service results in, ``ReportDocument`` out.

Each builder calls the same service functions as the matching API endpoints, so an export
contains exactly the values the API and the web app show for the same parameters. Builders
format nothing: they choose rows, columns and kinds, and leave layout to the renderers.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics.financial_metrics import METRIC_DEFINITIONS
from app.core.config import Settings
from app.core.version import METHODOLOGY_VERSION
from app.models.sec import Company, NormalizedFact, SecFiling
from app.reports.document import Cell, Column, Kind, ReportDocument, Table
from app.reports.policy import ExportPolicy
from app.schemas import forecasting as forecast_schema
from app.schemas import risk as risk_schema
from app.schemas.analytics import MetricResultOut, PeriodOut, StatementCell, View
from app.schemas.companies import Statement
from app.schemas.reports import (
    CompanySummaryParams,
    ComparisonParams,
    ForecastParams,
    PortfolioParams,
    PortfolioRiskParams,
    ReportParams,
    SecurityRiskParams,
)
from app.services import analytics, companies, forecasting, portfolios, risk

SEC = "sec_edgar"
FINANCIAL_STATEMENT = (
    "Figures normalized by FinSight from SEC filings; ratios are calculated. Not investment advice."
)
PORTFOLIO_STATEMENT = (
    "Portfolio records entered by the owner, valued with stored prices. Not investment advice."
)
STATEMENTS: tuple[tuple[Statement, str], ...] = (
    ("income_statement", "Income statement"),
    ("balance_sheet", "Balance sheet"),
    ("cash_flow_statement", "Cash flow statement"),
)
VIEW_LABELS = {"annual": "Annual", "quarterly": "Quarterly", "ttm": "Trailing twelve months"}
CELL_NOTES = {
    "unavailable": "Not reported",
    "invalid": "Invalid: conflicting values in one filing",
    "other_currency": "Reported only in another currency",
    "not_additive": "No TTM value for per-share amounts",
}
UNIT_KINDS: dict[str, Kind] = {
    "currency": "money_millions",
    "currency_per_share": "per_share",
    "shares": "shares",
    "pure": "number",
}
DISPLAY_KINDS: dict[str, Kind] = {
    "percent": "percent",
    "multiple": "multiple",
    "currency": "money_millions",
}
DOCS = "docs/FINANCIAL_METHODOLOGY.md"


def build(
    session: Session,
    settings: Settings,
    params: ReportParams,
    policy: ExportPolicy,
    generated_at: datetime,
) -> ReportDocument:
    match params:
        case CompanySummaryParams():
            doc = company_summary(session, settings, params, policy, generated_at)
        case ComparisonParams():
            doc = comparison(session, params, policy, generated_at)
        case PortfolioParams():
            doc = portfolio(session, params, policy, generated_at)
        case SecurityRiskParams():
            doc = security_risk(session, params, policy, generated_at)
        case PortfolioRiskParams():
            doc = portfolio_risk(session, params, policy, generated_at)
        case ForecastParams():
            doc = forecast(session, params, policy, generated_at)
    doc.sources = policy.used_sources()
    doc.notices = [*policy.notices(), *doc.notices]
    return doc


# --------------------------------------------------------------------------- shared helpers


def _decimal(value: str | None) -> Decimal | None:
    return Decimal(value) if value is not None else None


def _status_note(status: str, reason: str | None, detail: str | None = None) -> str:
    text = f"{status.replace('_', ' ').capitalize()}"
    if reason:
        text += f": {reason}"
    if detail:
        text += f" ({detail})"
    return text


def _statement_cell(cell: StatementCell, kind: Kind) -> Cell:
    if cell.status != "ok":
        return Cell(None, note=CELL_NOTES.get(cell.status, cell.status), kind=kind)
    flags = [label for flag, label in ((cell.is_restated, "restated"),) if flag]
    if cell.has_warning:
        flags.append("validation warning")
    return Cell(cell.value, note=", ".join(flags) or None, kind=kind)


def _metric_cell(result: MetricResultOut, kind: Kind) -> Cell:
    if result.status != "ok":
        return Cell(None, note=_status_note(result.status, result.reason), kind=kind)
    return Cell(_decimal(result.value_exact), kind=kind)


def _last(periods: Sequence[PeriodOut], count: int) -> int:
    """Index of the first period kept when only the last ``count`` are reported."""
    return max(0, len(periods) - count)


def _filings_table(session: Session, fact_ids: set[int]) -> Table:
    table = Table(
        "filings",
        "Filings behind these values",
        [
            Column("accession_number", "Accession number"),
            Column("form", "Form"),
            Column("filing_date", "Filed", "date"),
            Column("report_date", "Period", "date"),
            Column("url", "Archive URL"),
        ],
        notes=[
            "The filing each displayed value was selected from. Derived values (for example a "
            "fourth quarter from the annual total) also depend on the filings of their inputs; "
            "the source view in FinSight lists every filing behind a value."
        ],
    )
    if not fact_ids:
        return table
    filing_ids = set(
        session.scalars(
            select(NormalizedFact.selected_filing_id).where(NormalizedFact.id.in_(fact_ids))
        )
    )
    filing_ids.discard(None)
    filings = session.scalars(
        select(SecFiling)
        .where(SecFiling.id.in_(filing_ids))
        .order_by(SecFiling.filing_date.desc(), SecFiling.accession_number)
    )
    for f in filings:
        table.add(f.accession_number, f.form, f.filing_date, f.report_date, f.archive_url)
    return table


def _latest_filing_date(session: Session, cik: str) -> date | None:
    company = session.get(Company, cik)
    return company.latest_filing_date if company else None


def _formulas(metric_ids: Sequence[str]) -> list[tuple[str, str]]:
    return [(METRIC_DEFINITIONS[m].display_name, METRIC_DEFINITIONS[m].formula) for m in metric_ids]


# --------------------------------------------------------------------------- company summary


def company_summary(
    session: Session,
    settings: Settings,
    params: CompanySummaryParams,
    policy: ExportPolicy,
    generated_at: datetime,
) -> ReportDocument:
    cik = companies.parse_cik_param(params.cik)
    profile = companies.get_company(session, cik, settings)
    policy.use(SEC)
    view: View = params.view
    doc = ReportDocument(
        report_type="company_summary",
        title=f"{profile.name}: company summary",
        subtitle=f"CIK {profile.cik} · {VIEW_LABELS[view]}",
        generated_at=generated_at,
        data_as_of=profile.latest_filing_date,
        methodology_version=METHODOLOGY_VERSION,
        statement=FINANCIAL_STATEMENT,
        meta=[
            ("Company", profile.name),
            ("CIK", profile.cik),
            ("Tickers", ", ".join(profile.tickers) or "None"),
            ("SIC", f"{profile.sic_code or ''} {profile.sic_description or ''}".strip()),
            ("Fiscal year end (MMDD)", profile.fiscal_year_end or "Unknown"),
            ("View", VIEW_LABELS[view]),
            ("Latest filing", str(profile.latest_filing_date or "None")),
            (
                "Facts retrieved at (UTC)",
                profile.facts_retrieved_at.strftime("%Y-%m-%d %H:%M")
                if profile.facts_retrieved_at
                else "Never",
            ),
        ],
    )
    fact_ids: set[int] = set()
    currency = None
    for statement, title in STATEMENTS:
        st = analytics.statement_table(session, cik, statement, view)
        currency = st.currency
        start = _last(st.periods, params.periods)
        periods = st.periods[start:]
        table = Table(
            statement,
            title,
            [Column("line_item", "Line item")]
            + [Column(p.label, p.label, "money_millions", st.currency) for p in periods],
            notes=list(st.notes),
        )
        for row in st.rows:
            kind = UNIT_KINDS[row.line_item.unit_kind]
            cells = row.cells[start:]
            for cell in cells:
                fact_ids.update(cell.fact_ids)
            table.add(row.line_item.display_name, *(_statement_cell(c, kind) for c in cells))
        doc.tables.append(table)

    metrics = analytics.company_metrics(session, cik, view)
    start = _last(metrics.periods, params.periods)
    periods = metrics.periods[start:]
    ratios = Table(
        "ratios",
        "Ratios",
        [Column("metric", "Metric"), Column("category", "Category")]
        + [Column(p.label, p.label, "number", metrics.currency) for p in periods],
        notes=[
            "Ratios are fractions: Excel and PDF show percentages and multiples; CSV has the "
            "unrounded value. Formulas are in the appendix."
        ],
    )
    for series in metrics.metrics:
        kind = DISPLAY_KINDS[series.display_format]
        for result in series.results[start:]:
            for value in result.inputs:
                fact_ids.update(value.fact_ids)
        ratios.add(
            series.display_name,
            series.category.replace("_", " "),
            *(_metric_cell(r, kind) for r in series.results[start:]),
        )
    doc.tables.append(ratios)
    doc.tables.append(_filings_table(session, fact_ids))

    doc.meta.insert(5, ("Reporting currency", currency or "None"))
    doc.methodology = [
        (
            "Normalization",
            "Values are SEC XBRL facts normalized by FinSight: the most recently filed value "
            "for each period, never summed across concepts or converted between currencies. "
            f"Rules: {DOCS} §2.",
        ),
        ("Ratios", f"Calculated with exact decimals from the values above. Rules: {DOCS} §3."),
        *_formulas([s.metric_id for s in metrics.metrics]),
    ]
    doc.limitations = [
        "Only filings ingested into this FinSight instance are included.",
        "A value missing from a filing is reported as missing, never as zero.",
    ]
    return doc


# --------------------------------------------------------------------------- comparison


def comparison(
    session: Session, params: ComparisonParams, policy: ExportPolicy, generated_at: datetime
) -> ReportDocument:
    result = analytics.comparison(
        session,
        ",".join(params.ciks),
        params.view,
        None,
        params.fiscal_year,
        params.fiscal_period,
    )
    policy.use(SEC)
    names = ", ".join(c.name for c in result.companies)
    period = f"FY{result.fiscal_year}" + (
        f" {result.fiscal_period}" if result.fiscal_period != "FY" else ""
    )
    data_as_of = None
    for c in result.companies:
        profile_date = _latest_filing_date(session, c.cik)
        if profile_date and (data_as_of is None or profile_date > data_as_of):
            data_as_of = profile_date
    doc = ReportDocument(
        report_type="comparison",
        title=f"Comparison: {names}",
        subtitle=f"{VIEW_LABELS[result.view]} · {period}",
        generated_at=generated_at,
        data_as_of=data_as_of,
        methodology_version=result.methodology_version,
        statement=FINANCIAL_STATEMENT,
        meta=[
            ("Companies", names),
            ("View", VIEW_LABELS[result.view]),
            ("Fiscal period", period),
        ],
    )
    compared = Table(
        "companies",
        "Companies",
        [
            Column("cik", "CIK"),
            Column("name", "Company"),
            Column("fiscal_year_end", "Fiscal year end (MMDD)"),
            Column("currency", "Currency"),
            Column("period", "Period compared"),
            Column("period_end", "Period end", "date"),
        ],
    )
    for c in result.companies:
        compared.add(
            c.cik,
            c.name,
            c.fiscal_year_end,
            c.currency,
            Cell(c.period.label if c.period else None, note=None if c.period else "Not available"),
            c.period.period_end if c.period else None,
        )
    doc.tables.append(compared)

    metrics = Table(
        "metrics",
        "Metrics",
        [Column("metric", "Metric"), Column("category", "Category")]
        + [Column(c.cik, c.name, "number", c.currency) for c in result.companies],
    )
    for metric in result.metrics:
        kind = DISPLAY_KINDS[metric.display_format]
        metrics.add(
            metric.display_name,
            metric.category.replace("_", " "),
            *(_metric_cell(r.result, kind) for r in metric.results),
        )
    doc.tables.append(metrics)

    warnings = Table(
        "alignment_warnings",
        "Alignment warnings",
        [Column("code", "Code"), Column("message", "Message"), Column("ciks", "CIKs")],
    )
    for w in result.alignment_warnings:
        warnings.add(w.code, w.message, ", ".join(w.ciks))
    doc.tables.append(warnings)
    doc.methodology = [
        (
            "Comparison",
            "Each company's own fiscal period with the same fiscal year and quarter; periods "
            "are not calendar-aligned. Alignment warnings say where they differ. "
            f"Rules: {DOCS} §3.",
        ),
        *_formulas([m.metric_id for m in result.metrics]),
    ]
    doc.limitations = [
        "Values are in each company's reporting currency and are never converted.",
        "Fiscal years that end in different months cover different calendar periods.",
    ]
    return doc


# --------------------------------------------------------------------------- portfolio


def portfolio(
    session: Session, params: PortfolioParams, policy: ExportPolicy, generated_at: datetime
) -> ReportDocument:
    info = portfolios.get_portfolio(session, params.portfolio_id)
    held = portfolios.holdings(session, params.portfolio_id, params.as_of)
    perf = portfolios.portfolio_performance(session, params.portfolio_id, params.as_of)
    ledger = portfolios.list_transactions(session, params.portfolio_id, include_voided=True)
    ccy = held.base_currency
    doc = ReportDocument(
        report_type="portfolio",
        title=f"Portfolio: {info.name}",
        subtitle=f"As of {held.as_of.isoformat()} · {ccy}",
        generated_at=generated_at,
        data_as_of=held.as_of,
        methodology_version=None,
        statement=PORTFOLIO_STATEMENT,
        meta=[
            ("Portfolio", info.name),
            ("Description", info.description or ""),
            ("Base currency", ccy),
            ("Cost basis method", info.cost_basis_method.upper()),
            ("Benchmark", info.benchmark_symbol or "None"),
            ("Holdings as of", held.as_of.isoformat()),
        ],
    )

    holdings = Table(
        "holdings",
        "Holdings",
        [
            Column("symbol", "Symbol"),
            Column("name", "Name"),
            Column("quantity", "Quantity", "shares"),
            Column("average_cost", "Average cost", "money", ccy),
            Column("cost_basis", "Cost basis", "money", ccy),
            Column("price", "Price", "money", ccy),
            Column("price_date", "Price date", "date"),
            Column("price_source", "Price source"),
            Column("market_value", "Market value", "money", ccy),
            Column("unrealized_pnl", "Unrealized gain", "money", ccy),
            Column("unrealized_return", "Unrealized return", "percent"),
            Column("weight", "Weight", "percent"),
            Column("realized_pnl", "Realized gain", "money", ccy),
            Column("dividends", "Dividends", "money", ccy),
        ],
        notes=[
            "Price is the latest unadjusted close on or before the as-of date. Weight is the "
            "share of priced market value plus cash."
        ],
    )
    for h in held.holdings:
        source = h.price_source.code if h.price_source else None
        holdings.add(
            h.symbol,
            h.name,
            h.quantity,
            h.average_cost,
            h.cost_basis,
            policy.raw(h.price, source) if h.price is not None else Cell(None, note="Unpriced"),
            h.price_date,
            Cell(
                h.price_source.source_name if h.price_source else None,
                note="stale" if h.price_stale else None,
            ),
            h.market_value,
            h.unrealized_pnl,
            h.unrealized_return,
            h.weight,
            h.realized_pnl,
            h.dividends,
        )
    doc.tables.append(holdings)

    totals = Table(
        "totals",
        "Totals",
        [Column("item", "Item"), Column("value", "Value", "money", ccy)],
    )
    t = held.totals
    for label, value in (
        ("Cash", t.cash),
        ("Market value (priced positions)", t.market_value),
        ("Total value", t.total_value),
        ("Cost basis (priced positions)", t.cost_basis),
        ("Unrealized gain", t.unrealized_pnl),
        ("Realized gain", t.realized_pnl),
        ("Dividends", t.dividends),
        ("Fees", t.fees),
        ("Deposits", t.deposits),
        ("Withdrawals", t.withdrawals),
    ):
        totals.add(label, value)
    totals.add("Unpriced positions", Cell(t.unpriced_positions, kind="integer"))
    doc.tables.append(totals)

    closed = Table(
        "closed_positions",
        "Closed positions",
        [
            Column("symbol", "Symbol"),
            Column("realized_pnl", "Realized gain", "money", ccy),
            Column("dividends", "Dividends", "money", ccy),
        ],
    )
    for c in held.closed_positions:
        closed.add(c.symbol, c.realized_pnl, c.dividends)
    doc.tables.append(closed)

    summary = Table(
        "performance",
        "Performance",
        [Column("measure", "Measure"), Column("value", "Value", "percent")],
    )
    if perf.status == "available":
        summary.add("Start", Cell(perf.start, kind="date"))
        summary.add("End", Cell(perf.end, kind="date"))
        summary.add("Time-weighted return", perf.twr)
        summary.add(
            "Time-weighted return, annualized",
            Cell(
                perf.twr_annualized,
                note="Under a year" if perf.twr_annualized is None else None,
            ),
        )
        summary.add("Money-weighted return (XIRR, annual)", Cell(perf.xirr, note=perf.xirr_note))
        summary.add("End value", Cell(perf.end_value, kind="money"))
        summary.add("Net external flows", Cell(perf.net_external_flows, kind="money"))
        if perf.benchmark is not None:
            policy.use(perf.benchmark.source.code if perf.benchmark.source else None)
            summary.add(
                f"Benchmark {perf.benchmark.symbol} total return",
                Cell(perf.benchmark.total_return, note=perf.benchmark_reason),
            )
        elif perf.benchmark_reason:
            summary.add("Benchmark", Cell(None, note=perf.benchmark_reason))
    else:
        summary.add(
            "Performance", Cell(None, note=_status_note("unavailable", perf.reason, perf.detail))
        )
    doc.tables.append(summary)

    series = Table(
        "performance_series",
        "Daily value and returns",
        [
            Column("date", "Date", "date"),
            Column("value", "Value", "money", ccy),
            Column("net_flow", "Net flow", "money", ccy),
            Column("cumulative_return", "Cumulative return", "percent"),
            Column("benchmark_cumulative_return", "Benchmark cumulative return", "percent"),
        ],
        in_pdf=False,
    )
    for p in perf.points:
        series.add(p.date, p.value, p.net_flow, p.cumulative_return, p.benchmark_cumulative_return)
    doc.tables.append(series)

    transactions = Table(
        "transactions",
        "Transactions",
        [
            Column("id", "ID", "integer"),
            Column("trade_date", "Date", "date"),
            Column("type", "Type"),
            Column("symbol", "Symbol"),
            Column("quantity", "Quantity", "shares"),
            Column("price", "Trade price", "money", ccy),
            Column("fees", "Fees", "money", ccy),
            Column("amount", "Amount", "money", ccy),
            Column("split_ratio", "Split ratio", "number"),
            Column("cash_effect", "Cash effect", "money", ccy),
            Column("note", "Note"),
            Column("voided", "Voided"),
        ],
        notes=["Trade prices are the owner's own records. Voided entries are kept and marked."],
    )
    for txn in ledger.items:
        transactions.add(
            txn.id,
            txn.trade_date,
            txn.txn_type,
            txn.symbol,
            txn.quantity,
            txn.price,
            txn.fees,
            txn.amount,
            txn.split_ratio,
            txn.cash_effect,
            txn.note,
            Cell(
                f"Voided {txn.voided_at.date().isoformat()}" if txn.voided_at else None,
                note=txn.void_reason,
            ),
        )
    doc.tables.append(transactions)

    warnings = Table(
        "warnings",
        "Warnings",
        [Column("code", "Code"), Column("symbol", "Symbol"), Column("message", "Message")],
    )
    for w in held.warnings:
        warnings.add(w.code, w.symbol, w.message)
    doc.tables.append(warnings)

    for ref in perf.price_sources:
        policy.use(ref.code)
    doc.methodology = [
        ("Holdings", "Built from the transaction ledger; prices are stored daily closes."),
        ("Performance", perf.methodology),
        ("Rules", "docs/FINANCIAL_METHODOLOGY.md §4."),
    ]
    doc.limitations = [
        "Prices are only as accurate as their source; user-provided prices are not verified.",
        "The daily series is in the CSV and Excel versions only.",
    ]
    return doc


# --------------------------------------------------------------------------- risk


def _measure_row(table: Table, label: str, m: risk_schema.RiskMeasure, kind: Kind) -> None:
    note = None if m.status == "available" else _status_note(m.status, m.reason, m.detail)
    table.add(label, Cell(m.value, note=note, kind=kind), Cell(m.observations))


def _measures_table(measures: risk_schema.ReturnMeasures) -> Table:
    table = Table(
        "measures",
        "Risk measures",
        [
            Column("measure", "Measure"),
            Column("value", "Value", "number"),
            Column("observations", "Observations", "integer"),
        ],
    )
    _measure_row(table, "Volatility (annualized)", measures.volatility, "percent")
    _measure_row(table, "Maximum drawdown", measures.max_drawdown.measure, "percent")
    dd = measures.max_drawdown
    table.add("Drawdown peak", Cell(dd.peak_date, kind="date"), Cell(None))
    table.add("Drawdown trough", Cell(dd.trough_date, kind="date"), Cell(None))
    table.add(
        "Recovered on",
        Cell(dd.recovered_on, kind="date", note=None if dd.recovered_on else "Not recovered"),
        Cell(None),
    )
    _measure_row(table, "Sharpe ratio (annualized)", measures.sharpe, "number")
    _measure_row(table, "Beta", measures.beta, "number")
    _measure_row(table, "Correlation with benchmark", measures.correlation, "number")
    d = measures.downside
    note = None if d.status == "available" else _status_note(d.status, d.reason, d.detail)
    table.add("Worst day", Cell(d.worst_day, note=note, kind="percent"), Cell(d.observations))
    table.add("Worst day date", Cell(d.worst_day_date, kind="date"), Cell(None))
    table.add("Worst 21 days", Cell(d.worst_21_day, note=note, kind="percent"), Cell(None))
    table.add("Worst 21 days ending", Cell(d.worst_21_day_end, kind="date"), Cell(None))
    table.add("5% daily quantile", Cell(d.quantile_5, note=note, kind="percent"), Cell(None))
    return table


def _risk_meta(
    window: risk_schema.RiskWindow,
    benchmark: risk_schema.BenchmarkRef | None,
    rf: risk_schema.RiskFreeRef,
    policy: ExportPolicy,
) -> list[tuple[str, str]]:
    meta = [
        ("Window", f"{window.observations} of {window.requested_observations} daily returns"),
        ("Window start", str(window.start or "")),
        ("Window end", str(window.end or "")),
    ]
    if benchmark is not None:
        policy.use(benchmark.source.code if benchmark.source else None)
        meta.append(
            ("Benchmark", benchmark.symbol + (f" ({benchmark.reason})" if benchmark.reason else ""))
        )
    policy.use(rf.source.code if rf.source else None)
    meta.append(("Risk-free series", rf.series + ("" if rf.source else " (no stored rates)")))
    if rf.mean_annual_percent is not None:
        meta.append(
            ("Mean risk-free rate over the window (% per year)", str(rf.mean_annual_percent))
        )
    meta.append(("Rate conversion", rf.conversion))
    return meta


def _warnings_table(warnings: Sequence[risk_schema.RiskWarning]) -> Table:
    table = Table("warnings", "Warnings", [Column("code", "Code"), Column("message", "Message")])
    for w in warnings:
        table.add(w.code, w.message)
    return table


def security_risk(
    session: Session, params: SecurityRiskParams, policy: ExportPolicy, generated_at: datetime
) -> ReportDocument:
    result = risk.security_risk(session, params.symbol, params.window, params.benchmark, params.end)
    policy.use(result.price_source.code if result.price_source else None)
    doc = ReportDocument(
        report_type="security_risk",
        title=f"Risk: {result.symbol}",
        subtitle=f"{result.window.observations} daily returns to {result.window.end or 'n/a'}",
        generated_at=generated_at,
        data_as_of=result.window.end,
        methodology_version=None,
        statement=result.statement,
        meta=[
            ("Security", result.symbol),
            ("Currency", result.currency or ""),
            ("Price basis", (result.price_basis or "").replace("_", " ")),
            ("Price source", result.price_source.source_name if result.price_source else "None"),
            *_risk_meta(result.window, result.benchmark, result.risk_free, policy),
        ],
    )
    doc.tables.append(_measures_table(result.measures))
    doc.tables.append(_warnings_table(result.warnings))
    doc.methodology = [("Risk measures", result.methodology), ("Rules", f"{DOCS} §5.")]
    doc.limitations = [result.statement, "Past variability does not predict future risk."]
    return doc


def portfolio_risk(
    session: Session, params: PortfolioRiskParams, policy: ExportPolicy, generated_at: datetime
) -> ReportDocument:
    result = risk.portfolio_risk(session, params.portfolio_id, params.window, params.end)
    info = portfolios.get_portfolio(session, params.portfolio_id)
    for ref in result.price_sources:
        policy.use(ref.code)
    doc = ReportDocument(
        report_type="portfolio_risk",
        title=f"Portfolio risk: {info.name}",
        subtitle=f"{result.window.observations} daily returns to {result.window.end or 'n/a'}",
        generated_at=generated_at,
        data_as_of=result.window.end,
        methodology_version=None,
        statement=result.statement,
        meta=[
            ("Portfolio", info.name),
            ("Base currency", result.base_currency),
            ("Holdings as of", str(result.as_of or "")),
            *_risk_meta(result.window, result.benchmark, result.risk_free, policy),
        ],
    )
    doc.tables.append(_measures_table(result.measures))

    conc = Table(
        "concentration",
        "Concentration",
        [Column("measure", "Measure"), Column("value", "Value", "number")],
    )
    for label, c in (
        ("Holdings", result.concentration),
        ("Sectors (SIC divisions)", result.sector_concentration.concentration),
    ):
        note = None if c.status == "available" else _status_note(c.status, c.reason, c.detail)
        conc.add(f"{label}: HHI", Cell(c.hhi, note=note))
        conc.add(f"{label}: effective number", Cell(c.effective_n, note=note))
        conc.add(f"{label}: largest weight", Cell(c.top_1, note=c.top_1_name, kind="percent"))
        conc.add(f"{label}: top five weight", Cell(c.top_5, kind="percent"))
    conc.add(
        "Unclassified sector weight",
        Cell(result.sector_concentration.unclassified_weight, kind="percent"),
    )
    doc.tables.append(conc)

    weights = Table(
        "holding_weights",
        "Holding weights",
        [
            Column("symbol", "Symbol"),
            Column("market_value", "Market value", "money", result.base_currency),
            Column("weight", "Weight", "percent"),
            Column("sic_code", "SIC"),
            Column("division", "Division"),
            Column("division_name", "Division name"),
        ],
        notes=["Weights are shares of priced holdings' market value, without cash."],
    )
    for h in result.holdings:
        weights.add(h.symbol, h.market_value, h.weight, h.sic_code, h.division, h.division_name)
    doc.tables.append(weights)

    sectors = Table(
        "sector_weights",
        "Sector weights",
        [
            Column("division", "Division"),
            Column("division_name", "Name"),
            Column("weight", "Weight", "percent"),
        ],
        notes=[result.sector_concentration.classification],
    )
    for s in result.sector_concentration.divisions:
        sectors.add(s.division, s.division_name, s.weight)
    doc.tables.append(sectors)
    doc.tables.append(_warnings_table(result.warnings))
    doc.methodology = [("Risk measures", result.methodology), ("Rules", f"{DOCS} §5.")]
    doc.limitations = [result.statement, "Past variability does not predict future risk."]
    return doc


# --------------------------------------------------------------------------- forecast


def _forecast_kind(run: forecast_schema.ForecastRunDetail) -> Kind:
    return "percent" if run.target == "log_return" else "money_millions"


def forecast(
    session: Session, params: ForecastParams, policy: ExportPolicy, generated_at: datetime
) -> ReportDocument:
    run = forecasting.get_run(session, params.run_id)
    kind = _forecast_kind(run)
    unit = None if run.target == "log_return" else run.unit
    if run.subject.kind == "company":
        policy.use(SEC)
        subject = f"{run.subject.name or run.subject.cik} (CIK {run.subject.cik})"
    else:
        subject = run.subject.symbol or ""
        policy.use(run.inputs.price_source.code if run.inputs.price_source else None)
    target = {"revenue": "Revenue", "net_income": "Net income", "log_return": "Log return"}[
        run.target
    ]
    horizon = f"{run.horizon} {run.horizon_unit.replace('_', ' ')}"
    doc = ReportDocument(
        report_type="forecast",
        title=f"Forecast #{run.id}: {target}, {subject}",
        subtitle=f"{run.model} · {horizon} · as of {run.as_of.isoformat()}",
        generated_at=generated_at,
        data_as_of=run.as_of,
        methodology_version=run.model_version,
        statement=run.statement,
        meta=[
            ("Run", f"#{run.id}, created {run.created_at.strftime('%Y-%m-%d %H:%M')} UTC"),
            ("Target", f"{target} ({run.unit}, {run.frequency})"),
            ("Subject", subject),
            ("Model", f"{run.model} {run.model_version}"),
            ("Horizon", horizon),
            ("As of", run.as_of.isoformat()),
            ("Training window", f"{run.train_start} to {run.train_end}, {run.observations} obs."),
            ("Verdict", run.verdict.replace("_", " ")),
            ("Verdict detail", run.verdict_detail.detail),
            ("Interval level", f"{run.assumptions.interval_level:.0%}"),
        ],
    )
    if run.assumptions.bull_growth_pp is not None:
        doc.meta.append(
            (
                "Scenarios (growth shift, pp)",
                f"bull {run.assumptions.bull_growth_pp:+g}, "
                f"bear {run.assumptions.bear_growth_pp:+g}",
            )
        )

    points = Table(
        "forecast",
        "Forecast",
        [
            Column("series", "Series"),
            Column("role", "Role"),
            Column("scenario", "Scenario"),
            Column("step", "Step", "integer"),
            Column("target_label", "Period"),
            Column("target_period_end", "Period end", "date"),
            Column("point", "Point", kind, unit),
            Column("lower", "Lower", kind, unit),
            Column("upper", "Upper", kind, unit),
        ],
        notes=[
            f"Lower and upper are an empirical {run.assumptions.interval_level:.0%} interval "
            "from backtest errors; empty where too few errors exist."
        ],
    )
    for s in run.series:
        for p in s.points:
            points.add(
                s.series,
                s.role,
                s.scenario,
                p.step,
                p.target_label,
                p.target_period_end,
                p.point,
                p.lower,
                p.upper,
            )
    doc.tables.append(points)

    evaluation = Table(
        "evaluation",
        "Backtest evaluation",
        [
            Column("series", "Series"),
            Column("role", "Role"),
            Column("forecasts", "Forecasts", "integer"),
            Column("origins", "Origins", "integer"),
            Column("mae", "MAE", kind, unit),
            Column("rmse", "RMSE", kind, unit),
            Column("bias", "Bias", kind, unit),
            Column("mase", "MASE", "number"),
            Column("mape", "MAPE", "percent"),
        ],
    )
    for e in run.evaluations:
        evaluation.add(
            e.series,
            e.role,
            e.forecasts,
            e.origins,
            e.mae,
            e.rmse,
            e.bias,
            e.mase,
            Cell(e.mape, note=e.mape_note),
        )
    doc.tables.append(evaluation)

    if run.sensitivity is not None:
        sensitivity = Table(
            "sensitivity",
            "Sensitivity",
            [
                Column("growth_pp", "Growth shift (pp)", "number"),
                Column("final_value", "Final step", kind, unit),
                Column("total", "Sum over horizon", kind, unit),
            ],
        )
        for row in run.sensitivity:
            sensitivity.add(row.growth_pp, row.final_value, row.total)
        doc.tables.append(sensitivity)

    realized = Table(
        "realized",
        "Realized",
        [
            Column("series", "Series"),
            Column("role", "Role"),
            Column("step", "Step", "integer"),
            Column("target_label", "Period"),
            Column("point", "Forecast", kind, unit),
            Column("actual", "Actual", kind, unit),
            Column("error", "Error", kind, unit),
        ],
        notes=["Forecast steps whose actual value is now known; filled in on each export."],
    )
    for r in run.realized:
        realized.add(r.series, r.role, r.step, r.target_label, r.point, r.actual, r.error)
    doc.tables.append(realized)

    history = Table(
        "history",
        "Training history",
        [
            Column("label", "Period"),
            Column("period_end", "Period end", "date"),
            Column("value", "Value", kind, unit),
        ],
        notes=[
            "For returns: non-overlapping log returns over the horizon, derived from stored "
            "prices. For fundamentals: values as first filed."
        ],
        in_pdf=run.frequency == "quarterly",
    )
    for h in run.inputs.history:
        history.add(h.label, h.period_end, h.value)
    doc.tables.append(history)

    backtest = Table(
        "backtest",
        "Backtest records",
        [
            Column("series", "Series"),
            Column("origin_label", "Origin"),
            Column("target_label", "Target"),
            Column("step", "Step", "integer"),
            Column("forecast", "Forecast", kind, unit),
            Column("actual", "Actual", kind, unit),
        ],
        in_pdf=False,
    )
    for b in run.backtest:
        backtest.add(b.series, b.origin_label, b.target_label, b.step, b.forecast, b.actual)
    doc.tables.append(backtest)

    doc.methodology = [
        ("Model", run.model_description),
        ("Method", run.methodology),
        ("Description", "docs/FORECASTING.md"),
    ]
    if run.inputs.restated_periods:
        doc.methodology.append(
            (
                "Restatements",
                "Changed after first filing: " + ", ".join(run.inputs.restated_periods) + ".",
            )
        )
    doc.limitations = list(run.limitations)
    return doc
