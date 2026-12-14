"""Forecast runs (docs/FINANCIAL_METHODOLOGY.md §6).

* **Fundamentals** (revenue, net income): the quarterly series in USD from the company's SEC
  filings, **point in time**: only facts filed on or before the as-of date are normalized. The
  series is the contiguous run of quarters ending at the latest one; an invalid value ends it.
  Backtest origins replay every filing date: the history at an origin is the series as it was
  when that quarter was first filed, so later restatements are used only as actuals.
* **Returns**: daily log returns of a security's valuation-source prices dated on or before the
  as-of date (adjusted closes when every price has one).
* A run evaluates the model and its mandatory baselines walk-forward at the same origins, stores
  the paths, intervals, scenarios and metrics, and states the verdict. A run that cannot be
  computed is not stored; the request fails with the reason.
"""

from __future__ import annotations

import bisect
import calendar
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.errors import InvalidRequestError, NotFoundError
from app.forecasting import evaluation as ev
from app.forecasting.levels import (
    LEVEL_BASELINES,
    LEVEL_MODELS,
    SEASON,
    HistoryTooShortError,
    LevelForecaster,
)
from app.forecasting.returns import (
    HORIZONS,
    RETURN_BASELINES,
    RETURN_MODELS,
    ReturnForecaster,
    ReturnsTooShortError,
)
from app.forecasting.scenarios import adjusted_path, sensitivity
from app.ingestion.sec.repository import load_fact_inputs
from app.models import Company, ForecastEvaluation, ForecastPoint, ForecastRun, Security
from app.schemas.forecasting import (
    AccuracyRow,
    Assumptions,
    BacktestRecordOut,
    Evaluation,
    ForecastAccuracy,
    ForecastCatalog,
    ForecasterInfo,
    ForecastInputs,
    ForecastPointOut,
    ForecastRunCreate,
    ForecastRunDetail,
    ForecastRunList,
    ForecastRunSummary,
    ForecastSeries,
    RealizedPoint,
    SensitivityRowOut,
    SubjectRef,
    Target,
    TargetInfo,
    VerdictOut,
)
from app.services.companies import parse_cik_param
from app.services.market import valuation_prices
from app.services.risk import _levels, _security
from app.transforms.sec_normalization import FactInput, normalize_company

MODEL_VERSION = "1"
MAX_QUARTERS = 8
DEFAULT_QUARTERS = 4
DEFAULT_RETURN_HORIZON = 21
MAX_LISTED_RUNS = 500
FUNDAMENTAL_TARGETS: dict[str, str] = {"revenue": "Revenue", "net_income": "Net income"}

FUNDAMENTAL_METHOD = (
    "Walk-forward backtest with an expanding window: at each origin a forecaster sees only the "
    "quarters filed by then (as first reported) and forecasts up to {h} quarter(s) ahead; "
    "errors are measured against the as-of values. The model is compared with the seasonal "
    "naive and seasonal naive with drift baselines at the same origins. The interval is the "
    "10th to 90th percentile of the model's backtest errors at each step (needs 8 errors)."
)
RETURN_METHOD = (
    "Walk-forward backtest with an expanding window and non-overlapping {h}-day test windows: "
    "at each origin a forecaster sees only returns up to that day, and the ridge model trains "
    "only on windows that ended by then. The model is compared with the zero-return (random "
    "walk) and historical-mean baselines at the same origins. The interval is the 10th to 90th "
    "percentile of the model's backtest errors (needs 8 errors)."
)


# ---------------------------------------------------------------------------- catalog


def _level_info(f: LevelForecaster) -> ForecasterInfo:
    return ForecasterInfo(
        name=f.name, role=f.role, description=f.description, min_observations=f.min_history
    )


def _return_info(f: ReturnForecaster) -> ForecasterInfo:
    return ForecasterInfo(
        name=f.name,
        role=f.role,
        description=f.description,
        min_observations=f.min_returns(DEFAULT_RETURN_HORIZON),
    )


def catalog() -> ForecastCatalog:
    fundamentals = [
        TargetInfo(
            target=target,
            label=label,
            subject="company",
            unit="USD",
            frequency="quarterly",
            horizon_unit="quarters",
            horizons=list(range(1, MAX_QUARTERS + 1)),
            default_horizon=DEFAULT_QUARTERS,
            scenarios=True,
            models=[_level_info(f) for f in LEVEL_MODELS.values()],
            baselines=[_level_info(f) for f in LEVEL_BASELINES],
        )
        for target, label in FUNDAMENTAL_TARGETS.items()
    ]
    returns = TargetInfo(
        target="log_return",
        label="Log return",
        subject="security",
        unit="log_return",
        frequency="daily",
        horizon_unit="trading_days",
        horizons=list(HORIZONS),
        default_horizon=DEFAULT_RETURN_HORIZON,
        scenarios=False,
        models=[_return_info(f) for f in RETURN_MODELS.values()],
        baselines=[_return_info(f) for f in RETURN_BASELINES],
    )
    return ForecastCatalog(targets=[*fundamentals, returns])


# ---------------------------------------------------------------------------- quarterly series


QuarterKey = tuple[int, int]  # (fiscal year, quarter 1–4)


@dataclass(frozen=True)
class Quarter:
    key: QuarterKey
    period_end: date
    value: float

    @property
    def label(self) -> str:
        return _quarter_label(self.key)


def _quarter_label(key: QuarterKey) -> str:
    return f"FY{key[0]} Q{key[1]}"


def _next_key(key: QuarterKey, steps: int = 1) -> QuarterKey:
    index = key[0] * SEASON + key[1] - 1 + steps
    return index // SEASON, index % SEASON + 1


def _add_quarters(day: date, quarters: int) -> date:
    """The same position three months later, keeping month ends at month ends."""
    month_end = day.day == calendar.monthrange(day.year, day.month)[1]
    months = day.year * 12 + day.month - 1 + 3 * quarters
    year, month = divmod(months, 12)
    last = calendar.monthrange(year, month + 1)[1]
    return date(year, month + 1, last if month_end else min(day.day, last))


def quarterly_series(
    facts: Sequence[FactInput], fiscal_year_end: str | None, metric: str
) -> list[Quarter]:
    """The contiguous run of quarterly USD values ending at the latest valid quarter.

    A value that failed validation is left out and counts as a gap, like a missing quarter.
    """
    result = normalize_company(facts, fiscal_year_end)
    by_key: dict[QuarterKey, Quarter] = {}
    for obs in result.observations:
        if (
            obs.metric == metric
            and obs.frequency == "quarterly"
            and obs.unit == "USD"
            and obs.value is not None
            and obs.validation_status != "invalid"
            and obs.fiscal_period.startswith("Q")
        ):
            key = (obs.fiscal_year, int(obs.fiscal_period[1:]))
            by_key[key] = Quarter(key, obs.period_end, float(obs.value))
    if not by_key:
        return []
    keys = sorted(by_key)
    tail = [by_key[keys[-1]]]
    for key in reversed(keys[:-1]):
        if _next_key(key) != tail[-1].key:
            break
        tail.append(by_key[key])
    tail.reverse()
    return tail


@dataclass(frozen=True)
class PointInTime:
    final: list[Quarter]
    origins: list[ev.Origin]
    vintages: int
    restated: list[str]


def point_in_time(
    facts: Sequence[FactInput], fiscal_year_end: str | None, metric: str, as_of: date
) -> PointInTime:
    known = sorted((f for f in facts if f.filed_date <= as_of), key=lambda f: f.filed_date)
    filed = [f.filed_date for f in known]
    final = quarterly_series(known, fiscal_year_end, metric)
    position = {q.key: i for i, q in enumerate(final)}
    first_seen: dict[QuarterKey, ev.Origin] = {}
    first_value: dict[QuarterKey, float] = {}
    dates = sorted(set(filed))
    for day in dates:
        vintage = quarterly_series(
            known[: bisect.bisect_right(filed, day)], fiscal_year_end, metric
        )
        for i, quarter in enumerate(vintage):
            if quarter.key in first_value:
                continue
            first_value[quarter.key] = quarter.value
            if quarter.key in position:
                history = tuple(q.value for q in vintage[: i + 1])
                first_seen[quarter.key] = ev.Origin(position[quarter.key], history)
    restated = [q.label for q in final if q.key in first_value and first_value[q.key] != q.value]
    origins = sorted(first_seen.values(), key=lambda o: o.index)
    return PointInTime(final, origins, len(dates), restated)


# ---------------------------------------------------------------------------- create


def _today() -> date:
    return date.today()


def _as_of(value: date | None) -> date:
    today = _today()
    if value is None:
        return today
    if value > today:
        raise InvalidRequestError("The as-of date cannot be in the future.")
    return value


def _round(value: float | None, digits: int) -> float | None:
    return None if value is None else round(value, digits)


def _store_evaluations(
    session: Session, run_id: int, scores: list[ev.Score], roles: Mapping[str, str], digits: int
) -> None:
    for s in scores:
        session.add(
            ForecastEvaluation(
                run_id=run_id,
                series=s.series,
                role=roles[s.series],
                forecasts=s.forecasts,
                origins=s.origins,
                mae=_round(s.mae, digits),
                rmse=_round(s.rmse, digits),
                bias=_round(s.bias, digits),
                mase=_round(s.mase, 6),
                mape=_round(s.mape, 6),
                mape_note=s.mape_note,
            )
        )


def _interval(
    offsets: dict[int, ev.IntervalOffsets], step: int, point: float
) -> tuple[float | None, float | None]:
    found = offsets.get(step)
    if found is None:
        return None, None
    return point + found.low, point + found.high


def create_run(session: Session, body: ForecastRunCreate) -> ForecastRunDetail:
    as_of = _as_of(body.as_of)
    if body.target == "log_return":
        run = _create_return_run(session, body, as_of)
    else:
        run = _create_fundamental_run(session, body, as_of)
    session.commit()
    return get_run(session, run.id)


def _fundamental_model(name: str) -> LevelForecaster:
    model = LEVEL_MODELS.get(name)
    if model is None:
        raise InvalidRequestError(
            f"Unknown model {name!r} for fundamentals. Choose one of: {', '.join(LEVEL_MODELS)}."
        )
    return model


def _create_fundamental_run(session: Session, body: ForecastRunCreate, as_of: date) -> ForecastRun:
    model = _fundamental_model(body.model)
    if body.horizon > MAX_QUARTERS:
        raise InvalidRequestError(f"The horizon is at most {MAX_QUARTERS} quarters.")
    cik = parse_cik_param(body.cik or "")
    company = session.get(Company, cik)
    if company is None:
        raise NotFoundError(f"No company with CIK {cik} is registered.")
    facts = load_fact_inputs(session, cik)
    if not any(f.filed_date <= as_of for f in facts):
        raise InvalidRequestError(
            f"No filings of {company.name} were accepted on or before {as_of}."
        )
    pit = point_in_time(facts, company.fiscal_year_end, body.target, as_of)
    label = FUNDAMENTAL_TARGETS[body.target].lower()
    if len(pit.final) < model.min_history:
        raise InvalidRequestError(
            f"{model.name} needs at least {model.min_history} consecutive quarters of {label}; "
            f"{len(pit.final)} are available on {as_of}."
        )
    values = [q.value for q in pit.final]
    forecasters: list[LevelForecaster] = [model, *LEVEL_BASELINES]
    records = ev.backtest_levels(values, pit.origins, body.horizon, forecasters)
    floor = ev.mape_floor(values)
    scores = [ev.score(records, f.name, floor) for f in forecasters]
    verdict = ev.verdict(scores[0], scores[1:])
    try:
        fits = {f.name: f.forecast(values, body.horizon) for f in forecasters}
    except HistoryTooShortError as exc:  # pragma: no cover - checked above
        raise InvalidRequestError(str(exc)) from None

    last = pit.final[-1]
    labels = [
        (_quarter_label(_next_key(last.key, h)), _add_quarters(last.period_end, h))
        for h in range(1, body.horizon + 1)
    ]
    run = ForecastRun(
        target=body.target,
        cik=cik,
        model_name=model.name,
        model_version=MODEL_VERSION,
        frequency="quarterly",
        horizon=body.horizon,
        unit="USD",
        as_of=as_of,
        train_start=pit.final[0].period_end,
        train_end=last.period_end,
        observations=len(values),
        params=fits[model.name].params,
        assumptions={
            "bull_growth_pp": body.bull_growth_pp,
            "bear_growth_pp": body.bear_growth_pp,
            "interval_level": ev.INTERVAL_LEVEL,
        },
        verdict=verdict.status,
        verdict_detail=verdict.detail,
        inputs={
            "history": [
                {"label": q.label, "period_end": q.period_end.isoformat(), "value": q.value}
                for q in pit.final
            ],
            "vintages": pit.vintages,
            "restated_periods": pit.restated,
            "fiscal_year_end": company.fiscal_year_end,
        },
        backtest=[
            {
                "series": r.series,
                "origin_label": pit.final[r.origin].label,
                "target_label": pit.final[r.origin + r.step].label,
                "step": r.step,
                "forecast": round(r.forecast, 2),
                "actual": r.actual,
            }
            for r in records
        ],
        limitations=_fundamental_limitations(label, len(values), as_of, pit),
    )
    session.add(run)
    session.flush()
    roles = {f.name: f.role for f in forecasters}
    for f in forecasters:
        offsets = ev.interval_offsets(records, f.name)
        for step, value in enumerate(fits[f.name].path, start=1):
            low, high = _interval(offsets, step, value)
            _add_point(
                session, run.id, f.name, f.role, "base", step, labels[step - 1], value, low, high, 2
            )
    for scenario, growth in (("bull", body.bull_growth_pp), ("bear", body.bear_growth_pp)):
        for step, value in enumerate(adjusted_path(fits[model.name].path, growth), start=1):
            _add_point(
                session,
                run.id,
                model.name,
                "model",
                scenario,
                step,
                labels[step - 1],
                value,
                None,
                None,
                2,
            )
    _store_evaluations(session, run.id, scores, roles, 2)
    return run


def _add_point(
    session: Session,
    run_id: int,
    series: str,
    role: str,
    scenario: str,
    step: int,
    label: tuple[str, date | None],
    value: float,
    low: float | None,
    high: float | None,
    digits: int,
) -> None:
    session.add(
        ForecastPoint(
            run_id=run_id,
            series=series,
            role=role,
            scenario=scenario,
            step=step,
            target_label=label[0],
            target_period_end=label[1],
            point=round(value, digits),
            lower=_round(low, digits),
            upper=_round(high, digits),
        )
    )


def _fundamental_limitations(label: str, n: int, as_of: date, pit: PointInTime) -> list[str]:
    notes = [
        f"An estimate from {n} consecutive quarters of {label} filed with the SEC on or before "
        f"{as_of}; not a reported figure.",
        "Quarterly values are derived where a filing reports only year-to-date or annual "
        "amounts (for example Q4 = fiscal year − nine months).",
        "Backtest origins use each quarter as first filed; later restatements are used only "
        "as actuals.",
        "The interval is empirical: the spread of past backtest errors, not a guaranteed "
        "coverage. It is missing at steps with fewer than 8 errors.",
        "Bull and bear scenarios are assumptions you set, not probabilities.",
        "The model sees only this series: no guidance, acquisitions, accounting changes or "
        "economic conditions.",
    ]
    if pit.restated:
        notes.append(
            f"{len(pit.restated)} quarter(s) changed after first filing: {', '.join(pit.restated)}."
        )
    return notes


def _return_model(name: str) -> ReturnForecaster:
    model = RETURN_MODELS.get(name)
    if model is None:
        raise InvalidRequestError(
            f"Unknown model {name!r} for returns. Choose one of: {', '.join(RETURN_MODELS)}."
        )
    return model


def _create_return_run(session: Session, body: ForecastRunCreate, as_of: date) -> ForecastRun:
    model = _return_model(body.model)
    horizon = body.horizon
    if horizon not in HORIZONS:
        raise InvalidRequestError(
            f"Return horizons are {', '.join(str(h) for h in HORIZONS)} trading days."
        )
    security = _security(session, body.symbol or "")
    found = valuation_prices(session, [security.id]).get(security.id)
    if found is None:
        raise NotFoundError(f"No prices are stored for {security.symbol}.")
    points = [p for p in found.series.points if p.price_date <= as_of]
    levels, basis = _levels(points)
    if any(value <= 0 for _, value in levels):  # pragma: no cover - prices are validated
        raise InvalidRequestError("A price is not positive, so log returns are undefined.")
    returns = [math.log(levels[i][1] / levels[i - 1][1]) for i in range(1, len(levels))]
    need = model.min_returns(horizon)
    if len(returns) < need:
        raise InvalidRequestError(
            str(ReturnsTooShortError(model.name, len(returns), need))
            + f" ({len(levels)} prices on or before {as_of})."
        )
    forecasters: list[ReturnForecaster] = [model, *RETURN_BASELINES]
    records = ev.backtest_returns(returns, horizon, forecasters, 0)
    scores = [ev.score(records, f.name, None) for f in forecasters]
    verdict = ev.verdict(scores[0], scores[1:])
    fits = {f.name: f.forecast(returns, horizon) for f in forecasters}
    dates = [d for d, _ in levels]
    last_date = dates[-1]
    # Past non-overlapping H-day returns ending on the last price.
    history = [
        {
            "label": dates[end].isoformat(),
            "period_end": dates[end].isoformat(),
            "value": round(math.log(levels[end][1] / levels[end - horizon][1]), 10),
        }
        for end in range(len(levels) - 1, horizon - 1, -horizon)
    ][::-1]
    run = ForecastRun(
        target="log_return",
        security_id=security.id,
        model_name=model.name,
        model_version=MODEL_VERSION,
        frequency="daily",
        horizon=horizon,
        unit="log_return",
        as_of=as_of,
        train_start=dates[0],
        train_end=last_date,
        observations=len(returns),
        params=fits[model.name].params,
        assumptions={
            "bull_growth_pp": None,
            "bear_growth_pp": None,
            "interval_level": ev.INTERVAL_LEVEL,
        },
        verdict=verdict.status,
        verdict_detail=verdict.detail,
        inputs={
            "history": history,
            "vintages": None,
            "restated_periods": [],
            "price_basis": basis,
            "price_source": found.source.model_dump(mode="json"),
            "last_price_date": last_date.isoformat(),
        },
        backtest=[
            {
                "series": r.series,
                # returns[i] ends on price i + 1
                "origin_label": dates[r.origin + 1].isoformat(),
                "target_label": dates[r.origin + 1 + horizon].isoformat(),
                "step": 1,
                "forecast": round(r.forecast, 10),
                "actual": round(r.actual, 10),
            }
            for r in records
        ],
        limitations=_return_limitations(
            horizon, len(returns), as_of, basis, found.source.user_provided
        ),
    )
    session.add(run)
    session.flush()
    label = (f"{horizon} trading days after {last_date}", None)
    for f in forecasters:
        offsets = ev.interval_offsets(records, f.name)
        value = fits[f.name].value
        low, high = _interval(offsets, 1, value)
        _add_point(session, run.id, f.name, f.role, "base", 1, label, value, low, high, 10)
    _store_evaluations(session, run.id, scores, {f.name: f.role for f in forecasters}, 10)
    return run


def _return_limitations(
    horizon: int, n: int, as_of: date, basis: str | None, user_provided: bool
) -> list[str]:
    notes = [
        f"An estimate of the {horizon}-trading-day log return from {n} daily returns dated on "
        f"or before {as_of}; not a price target or investment advice.",
        "Returns at these horizons are close to unpredictable. A model that does not beat the "
        "zero-return baseline out of sample should not be relied on.",
        "The interval is empirical: the spread of past backtest errors, not a guaranteed "
        "coverage. Markets can move far outside it.",
        "Prices are not versioned: a later correction to a stored price changes the history.",
        "No transaction costs, taxes or dividends beyond those in adjusted closes.",
    ]
    if basis == "close":
        notes.append(
            "Some prices have no adjusted close, so returns use unadjusted closes: splits and "
            "dividends distort them."
        )
    if user_provided:
        notes.append(
            "The prices were supplied by you (CSV import); FinSight has not verified them."
        )
    return notes


# ---------------------------------------------------------------------------- read


def _run(session: Session, run_id: int) -> ForecastRun:
    run = session.get(ForecastRun, run_id)
    if run is None:
        raise NotFoundError(f"No forecast run {run_id} is stored.")
    return run


def _subject(session: Session, run: ForecastRun) -> SubjectRef:
    if run.cik is not None:
        company = session.get(Company, run.cik)
        return SubjectRef(
            kind="company", cik=run.cik, symbol=None, name=company.name if company else None
        )
    security = session.get(Security, run.security_id)
    return SubjectRef(
        kind="security",
        cik=None,
        symbol=security.symbol if security else None,
        name=security.name if security else None,
    )


def _summary_fields(session: Session, run: ForecastRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "target": run.target,
        "subject": _subject(session, run),
        "model": run.model_name,
        "horizon": run.horizon,
        "horizon_unit": "trading_days" if run.target == "log_return" else "quarters",
        "as_of": run.as_of,
        "train_start": run.train_start,
        "train_end": run.train_end,
        "verdict": run.verdict,
        "created_at": run.created_at,
    }


def list_runs(
    session: Session, target: Target | None, cik: str | None, symbol: str | None
) -> ForecastRunList:
    query = select(ForecastRun).order_by(ForecastRun.created_at.desc(), ForecastRun.id.desc())
    if target is not None:
        query = query.where(ForecastRun.target == target)
    if cik is not None:
        query = query.where(ForecastRun.cik == parse_cik_param(cik))
    if symbol is not None:
        query = query.where(ForecastRun.security_id == _security(session, symbol).id)
    runs = session.scalars(query.limit(MAX_LISTED_RUNS)).all()
    return ForecastRunList(
        items=[ForecastRunSummary(**_summary_fields(session, run)) for run in runs]
    )


def _description(name: str) -> str:
    for f in (*LEVEL_MODELS.values(), *LEVEL_BASELINES):
        if f.name == name:
            return f.description
    for r in (*RETURN_MODELS.values(), *RETURN_BASELINES):
        if r.name == name:
            return r.description
    return ""  # pragma: no cover - every stored series is registered


def _points(session: Session, run_id: int) -> list[ForecastPoint]:
    return list(
        session.scalars(
            select(ForecastPoint)
            .where(ForecastPoint.run_id == run_id)
            .order_by(
                ForecastPoint.role.desc(),
                ForecastPoint.series,
                ForecastPoint.scenario,
                ForecastPoint.step,
            )
        ).all()
    )


def _series(points: list[ForecastPoint]) -> list[ForecastSeries]:
    grouped: dict[tuple[str, str], list[ForecastPoint]] = defaultdict(list)
    for p in points:
        grouped[(p.series, p.scenario)].append(p)
    order = {"base": 0, "bull": 1, "bear": 2}
    keys = sorted(grouped, key=lambda k: (grouped[k][0].role != "model", order[k[1]], k[0]))
    return [
        ForecastSeries(
            series=series,
            role=grouped[(series, scenario)][0].role,
            scenario=scenario,
            description=_description(series),
            points=[
                ForecastPointOut(
                    step=p.step,
                    target_label=p.target_label,
                    target_period_end=p.target_period_end,
                    point=p.point,
                    lower=p.lower,
                    upper=p.upper,
                )
                for p in grouped[(series, scenario)]
            ],
        )
        for series, scenario in keys
    ]


def get_run(session: Session, run_id: int) -> ForecastRunDetail:
    run = _run(session, run_id)
    points = _points(session, run.id)
    evaluations = session.scalars(
        select(ForecastEvaluation)
        .where(ForecastEvaluation.run_id == run.id)
        .order_by(ForecastEvaluation.role.desc(), ForecastEvaluation.series)
    ).all()
    base_model = [p.point for p in points if p.role == "model" and p.scenario == "base"]
    not_beaten = [
        e.series
        for e in evaluations
        if run.verdict == "does_not_beat_baseline"
        and e.role == "baseline"
        and e.mae is not None
        and any(m.mae is not None and m.mae >= e.mae for m in evaluations if m.role == "model")
    ]
    method = FUNDAMENTAL_METHOD if run.target != "log_return" else RETURN_METHOD
    return ForecastRunDetail(
        **_summary_fields(session, run),
        model_version=run.model_version,
        model_description=_description(run.model_name),
        unit=run.unit,
        frequency=run.frequency,
        observations=run.observations,
        params=run.params,
        assumptions=Assumptions(**run.assumptions),
        inputs=ForecastInputs(**run.inputs),
        series=_series(points),
        evaluations=[
            Evaluation(
                series=e.series,
                role=e.role,
                forecasts=e.forecasts,
                origins=e.origins,
                mae=e.mae,
                rmse=e.rmse,
                bias=e.bias,
                mase=e.mase,
                mape=e.mape,
                mape_note=e.mape_note,
            )
            for e in evaluations
        ],
        verdict_detail=VerdictOut(
            status=run.verdict,
            detail=run.verdict_detail,
            not_beaten=not_beaten,
        ),
        backtest=[BacktestRecordOut(**r) for r in run.backtest],
        sensitivity=(
            [
                SensitivityRowOut(
                    growth_pp=row.growth_pp,
                    final_value=round(row.final_value, 2),
                    total=round(row.total, 2),
                )
                for row in sensitivity(base_model)
            ]
            if run.target != "log_return" and base_model
            else None
        ),
        realized=_realized(session, run, points, _Actuals(session)),
        limitations=run.limitations,
        methodology=method.format(h=run.horizon),
    )


def delete_run(session: Session, run_id: int) -> None:
    run = _run(session, run_id)
    session.execute(delete(ForecastRun).where(ForecastRun.id == run.id))
    session.commit()


# ---------------------------------------------------------------------------- accuracy


class _Actuals:
    """Current actuals (all filings, all prices), cached per company metric or security."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.quarters: dict[tuple[str, str], dict[str, float]] = {}
        self.prices: dict[int, tuple[list[date], list[float]]] = {}

    def quarter_values(self, cik: str, metric: str) -> dict[str, float]:
        key = (cik, metric)
        if key not in self.quarters:
            company = self.session.get(Company, cik)
            facts = load_fact_inputs(self.session, cik)
            series = quarterly_series(facts, company.fiscal_year_end if company else None, metric)
            self.quarters[key] = {q.label: q.value for q in series}
        return self.quarters[key]

    def price_levels(self, security_id: int) -> tuple[list[date], list[float]]:
        if security_id not in self.prices:
            found = valuation_prices(self.session, [security_id]).get(security_id)
            levels, _ = _levels(found.series.points if found else [])
            self.prices[security_id] = ([d for d, _ in levels], [v for _, v in levels])
        return self.prices[security_id]


def _realized(
    session: Session, run: ForecastRun, points: list[ForecastPoint], actuals: _Actuals
) -> list[RealizedPoint]:
    base = [p for p in points if p.scenario == "base"]
    digits = 10 if run.target == "log_return" else 2
    found: dict[int, float] = {}
    if run.target == "log_return" and run.security_id is not None:
        dates, values = actuals.price_levels(run.security_id)
        i = bisect.bisect_left(dates, run.train_end)
        if i < len(dates) and dates[i] == run.train_end and i + run.horizon < len(dates):
            found[1] = round(math.log(values[i + run.horizon] / values[i]), 10)
    elif run.cik is not None:
        known = actuals.quarter_values(run.cik, run.target)
        for p in base:
            if p.target_label in known:
                found[p.step] = known[p.target_label]
    return [
        RealizedPoint(
            series=p.series,
            role=p.role,
            step=p.step,
            target_label=p.target_label,
            point=p.point,
            actual=found[p.step],
            error=round(p.point - found[p.step], digits),
        )
        for p in base
        if p.step in found
    ]


def accuracy(session: Session, target: Target | None) -> ForecastAccuracy:
    query = select(ForecastRun).order_by(ForecastRun.id)
    if target is not None:
        query = query.where(ForecastRun.target == target)
    actuals = _Actuals(session)
    errors: dict[tuple[str, str, str], list[float]] = defaultdict(list)
    runs: dict[tuple[str, str, str], set[int]] = defaultdict(set)
    for run in session.scalars(query).all():
        points = _points(session, run.id)
        for p in points:
            if p.scenario == "base":
                runs[(run.target, p.series, p.role)].add(run.id)
        for r in _realized(session, run, points, actuals):
            errors[(run.target, r.series, r.role)].append(r.error)
    items = []
    for key in sorted(runs, key=lambda k: (k[0], k[2] != "model", k[1])):
        errs = errors.get(key, [])
        digits = 10 if key[0] == "log_return" else 2
        items.append(
            AccuracyRow(
                target=key[0],
                series=key[1],
                role=key[2],
                runs=len(runs[key]),
                realized=len(errs),
                mae=round(sum(abs(e) for e in errs) / len(errs), digits) if errs else None,
                bias=round(sum(errs) / len(errs), digits) if errs else None,
            )
        )
    return ForecastAccuracy(items=items)
