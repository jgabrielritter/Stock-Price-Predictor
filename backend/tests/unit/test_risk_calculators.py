"""Risk calculators against hand-computed SYNTHETIC series.

Each expected value is derived in the comment beside it. Small windows pass
``min_observations`` explicitly; the 60-observation default has its own test.
"""

from __future__ import annotations

import math
from datetime import date
from decimal import Decimal

import pytest

from app.risk.calculators import (
    RiskFreeRates,
    align,
    beta,
    concentration,
    correlation,
    downside,
    max_drawdown,
    quantile,
    sector_concentration,
    sharpe,
    simple_returns,
    volatility,
    window,
)
from app.risk.sectors import sic_division
from tests.price_helpers import weekdays

START = date(2024, 1, 1)  # a Monday


def levels_from(values: list[float]) -> list[tuple[date, float]]:
    return list(zip(weekdays(START, len(values)), values, strict=True))


def compound(returns: list[float], base: float = 100.0) -> list[tuple[date, float]]:
    values = [base]
    for r in returns:
        values.append(values[-1] * (1 + r))
    return levels_from(values)


def zero_rate() -> RiskFreeRates:
    return RiskFreeRates([(d, Decimal("0")) for d in weekdays(START, 40)])


def flat_rate(percent: str) -> RiskFreeRates:
    return RiskFreeRates([(d, Decimal(percent)) for d in weekdays(START, 40)])


# ---------------------------------------------------------------------------- returns, windows


def test_simple_returns_are_dated_by_the_later_level() -> None:
    levels = levels_from([100, 110, 99])
    returns = simple_returns(levels)
    assert [d for d, _ in returns] == [date(2024, 1, 2), date(2024, 1, 3)]
    assert [r for _, r in returns] == pytest.approx([0.10, -0.10])


def test_window_keeps_size_plus_one_levels_up_to_end() -> None:
    levels = levels_from([1, 2, 3, 4, 5])
    assert [v for _, v in window(levels, 2)] == [3, 4, 5]
    assert [v for _, v in window(levels, 2, end=date(2024, 1, 4))] == [2, 3, 4]
    assert [v for _, v in window(levels, 10)] == [1, 2, 3, 4, 5]


def test_align_keeps_shared_dates_only() -> None:
    a = levels_from([1, 2, 3])
    b = [a[0], a[2]]
    left, right = align(a, b)
    assert [d for d, _ in left] == [d for d, _ in right] == [a[0][0], a[2][0]]


# ---------------------------------------------------------------------------- volatility


def test_volatility_of_alternating_log_returns() -> None:
    # Log returns +a, −a, +a, −a with a = 0.01: mean 0, sample variance 4a²/3, so the
    # annualized volatility is (2a/√3)·√252 = 0.02·√84 = 0.18330303.
    a = 0.01
    levels = levels_from([1, math.exp(a), 1, math.exp(a), 1])
    result = volatility(levels, min_observations=4)
    assert result.status == "available"
    assert result.observations == 4
    assert result.value == pytest.approx(0.02 * math.sqrt(84))


def test_volatility_needs_the_minimum_and_never_extrapolates() -> None:
    levels = levels_from([100.0 + (i % 3) for i in range(60)])  # 59 returns
    result = volatility(levels)
    assert result.status == "unavailable"
    assert result.reason == "insufficient_data"
    assert result.detail == "59 return observation(s) in the window; at least 60 are needed."
    assert volatility(levels_from([100.0 + (i % 3) for i in range(61)])).status == "available"


def test_constant_series_has_zero_volatility() -> None:
    assert volatility(levels_from([5, 5, 5]), min_observations=2).value == 0.0


# ---------------------------------------------------------------------------- drawdown


def test_max_drawdown_reports_peak_trough_and_recovery() -> None:
    # Peak 120 (Jan 2), trough 90 (Jan 3): 90/120 − 1 = −0.25. 130 on Jan 5 recovers it.
    # The later fall 130 → 117 is −0.10, smaller.
    levels = levels_from([100, 120, 90, 110, 130, 117])
    result = max_drawdown(levels, min_observations=5)
    assert result.measure.value == pytest.approx(-0.25)
    assert (result.peak_date, result.trough_date) == (date(2024, 1, 2), date(2024, 1, 3))
    assert result.recovered_on == date(2024, 1, 5)


def test_drawdown_without_recovery_and_rising_series() -> None:
    falling = max_drawdown(levels_from([100, 80, 90]), min_observations=2)
    assert falling.measure.value == pytest.approx(-0.20)
    assert falling.recovered_on is None
    rising = max_drawdown(levels_from([1, 2, 3]), min_observations=2)
    assert rising.measure.value == 0.0
    assert rising.peak_date is None


# ---------------------------------------------------------------------------- Sharpe


def test_sharpe_with_zero_rate() -> None:
    # Returns 0.02, −0.01, 0.02, −0.01: mean 0.005, sample std √0.0003.
    # Sharpe = 0.005·252 / (√0.0003·√252) = 0.005·√252 / √0.0003 = 4.58257569.
    levels = compound([0.02, -0.01, 0.02, -0.01])
    result = sharpe(levels, zero_rate(), min_observations=4)
    assert result.value == pytest.approx(0.005 * math.sqrt(252) / math.sqrt(0.0003))


def test_sharpe_subtracts_the_daily_rate() -> None:
    # DTB3 5.04 % → daily (1.0504)^(1/252) − 1; the mean shifts by it, the std does not.
    daily = 1.0504 ** (1 / 252) - 1
    levels = compound([0.02, -0.01, 0.02, -0.01])
    result = sharpe(levels, flat_rate("5.04"), min_observations=4)
    expected = (0.005 - daily) * 252 / (math.sqrt(0.0003) * math.sqrt(252))
    assert result.value == pytest.approx(expected)


def test_sharpe_without_rates_is_unavailable_not_zero() -> None:
    levels = compound([0.02, -0.01, 0.02])
    missing = sharpe(levels, None, min_observations=3)
    assert (missing.status, missing.reason, missing.value) == (
        "unavailable",
        "no_risk_free_rate",
        None,
    )
    assert sharpe(levels, RiskFreeRates([]), min_observations=3).reason == "no_risk_free_rate"


def test_rate_gap_inside_the_window_makes_sharpe_unavailable() -> None:
    # A rate on Jan 1 only covers return dates up to Jan 8 (7 days); Jan 9 is uncovered.
    rates = RiskFreeRates([(date(2024, 1, 1), Decimal("5"))])
    levels = compound([0.01, -0.01] * 4)  # return dates Jan 2 … Jan 11
    result = sharpe(levels, rates, min_observations=8)
    assert result.reason == "no_risk_free_rate"
    assert result.detail is not None and "2024-01-09" in result.detail


def test_rate_lookup_carries_forward_up_to_seven_days() -> None:
    rates = RiskFreeRates([(date(2024, 1, 5), Decimal("5.04"))])
    assert rates.annual_percent(date(2024, 1, 4)) is None
    assert rates.annual_percent(date(2024, 1, 12)) == pytest.approx(5.04)
    assert rates.annual_percent(date(2024, 1, 13)) is None
    assert rates.daily(date(2024, 1, 8)) == pytest.approx(1.0504 ** (1 / 252) - 1)


def test_zero_variance_excess_returns_are_unavailable() -> None:
    levels = compound([0.01, 0.01, 0.01])
    assert sharpe(levels, zero_rate(), min_observations=3).reason == "zero_variance"


# ---------------------------------------------------------------------------- beta


def test_beta_of_twice_the_market_is_two_with_or_without_a_rate() -> None:
    # aₜ = 2mₜ. With r_f = 0, Cov(2m, m)/Var(m) = 2.
    market_returns = [0.01, -0.01, 0.02, 0.0]
    market = compound(market_returns)
    asset = compound([2 * r for r in market_returns])
    assert beta(asset, market, zero_rate(), min_observations=4).value == pytest.approx(2.0)
    # With a constant daily rate c: Cov(2m − c, m − c) / Var(m − c) = 2·Var(m)/Var(m) = 2.
    with_rate = beta(asset, market, flat_rate("5.04"), min_observations=4)
    assert with_rate.value == pytest.approx(2.0)
    assert with_rate.observations == 4


def test_beta_uses_shared_dates_only() -> None:
    market = compound([0.01, -0.01, 0.02, 0.0, 0.01])
    asset = [market[i] for i in (0, 1, 2, 4, 5)]  # asset skips one day
    result = beta(asset, market, zero_rate(), min_observations=4)
    # Over the shared dates the series are identical, so beta is exactly 1.
    assert result.value == pytest.approx(1.0)
    assert result.observations == 4


def test_beta_without_rates_is_unavailable() -> None:
    market = compound([0.01, -0.01, 0.02])
    result = beta(market, market, None, min_observations=3)
    assert result.reason == "no_risk_free_rate"


# ---------------------------------------------------------------------------- correlation


def test_correlation_hand_example() -> None:
    # x = 1 %, 2 %, 3 %; y = 1 %, 3 %, 2 %. Deviations (−1, 0, 1) and (−1, 1, 0) in points:
    # Σ products = 1, Σx² = Σy² = 2, so r = 1/2.
    x = compound([0.01, 0.02, 0.03])
    y = compound([0.01, 0.03, 0.02])
    result = correlation(x, y, min_observations=3)
    assert result.value == pytest.approx(0.5)
    assert result.observations == 3


def test_correlation_extremes_and_constant_series() -> None:
    m = [0.01, -0.02, 0.015, 0.0]
    same = correlation(compound(m), compound([2 * r + 0.001 for r in m]), min_observations=4)
    assert same.value == pytest.approx(1.0)
    opposite = correlation(compound(m), compound([-r for r in m]), min_observations=4)
    assert opposite.value == pytest.approx(-1.0)
    flat = correlation(compound(m), levels_from([5, 5, 5, 5, 5]), min_observations=4)
    assert flat.reason == "zero_variance"


# ---------------------------------------------------------------------------- downside


def test_quantile_is_type_seven() -> None:
    # Position (5 − 1)·0.05 = 0.2 → 1 + 0.2·(2 − 1) = 1.2.
    assert quantile([5.0, 3.0, 1.0, 2.0, 4.0], 0.05) == pytest.approx(1.2)
    assert quantile([7.0], 0.05) == 7.0


def test_downside_worst_day_worst_21_days_and_quantile() -> None:
    # Levels 100, 101, …, 125 except level 10 = 90.
    values = [100.0 + i for i in range(26)]
    values[10] = 90.0
    levels = levels_from(values)
    result = downside(levels, min_observations=25)
    # Worst day: 90/109 − 1 on the 11th weekday.
    assert result.worst_day == pytest.approx(90 / 109 - 1)
    assert result.worst_day_date == levels[10][0]
    # 21-observation returns end at levels 21…25: (100+i)/(79+i) − 1 falls with i: 125/104 − 1.
    assert result.worst_period == pytest.approx(125 / 104 - 1)
    assert result.worst_period_end == levels[25][0]
    # 25 returns; position 24·0.05 = 1.2 between the two smallest positive returns,
    # 125/124 − 1 and 124/123 − 1.
    low, high = 125 / 124 - 1, 124 / 123 - 1
    assert result.quantile_5 == pytest.approx(low + 0.2 * (high - low))


def test_downside_needs_21_returns_even_with_a_lower_minimum() -> None:
    result = downside(levels_from([100.0 + i for i in range(21)]), min_observations=5)
    assert (result.status, result.reason) == ("unavailable", "insufficient_data")


# ---------------------------------------------------------------------------- concentration


def test_concentration_hhi_effective_n_and_top_weights() -> None:
    # Weights 0.5, 0.3, 0.2: HHI = 0.25 + 0.09 + 0.04 = 0.38; effective N = 1/0.38.
    result = concentration({"A": Decimal(50), "B": Decimal(30), "C": Decimal(20)})
    assert result.hhi == pytest.approx(0.38)
    assert result.effective_n == pytest.approx(1 / 0.38)
    assert result.top_1 == pytest.approx(0.5)
    assert result.top_1_name == "A"
    assert result.top_5 == pytest.approx(1.0)


def test_top_five_of_six_equal_holdings_and_no_holdings() -> None:
    six = concentration({s: Decimal(1) for s in "ABCDEF"})
    assert six.top_5 == pytest.approx(5 / 6)
    assert six.effective_n == pytest.approx(6.0)
    empty = concentration({"A": Decimal(0)})
    assert (empty.status, empty.reason) == ("unavailable", "no_priced_holdings")


@pytest.mark.parametrize(
    ("sic", "division"),
    [
        ("0100", "A"),
        ("1311", "B"),
        ("1531", "C"),
        ("3571", "D"),
        ("4911", "E"),
        ("5045", "F"),
        ("5331", "G"),
        ("6021", "H"),
        ("7372", "I"),
        ("9721", "J"),
        ("9995", "K"),
        ("1800", None),
        ("6800", None),
        ("9800", None),
        ("357", None),
        (None, None),
    ],
)
def test_sic_divisions(sic: str | None, division: str | None) -> None:
    assert sic_division(sic) == division


def test_sector_concentration_only_when_every_holding_is_classified() -> None:
    values = {"A": Decimal(50), "B": Decimal(30), "C": Decimal(20)}
    # D = 0.5 + 0.2 = 0.7, H = 0.3: HHI = 0.49 + 0.09 = 0.58.
    result, unclassified = sector_concentration(values, {"A": "D", "B": "H", "C": "D"})
    assert result.hhi == pytest.approx(0.58)
    assert result.top_1_name == "D"
    assert unclassified == 0.0
    partial, unclassified = sector_concentration(values, {"A": "D", "B": "H", "C": None})
    assert (partial.status, partial.reason, partial.hhi) == (
        "unavailable",
        "unclassified_holdings",
        None,
    )
    assert unclassified == pytest.approx(0.2)
    assert [name for name, _ in partial.weights] == ["D", "H"]
    assert [weight for _, weight in partial.weights] == pytest.approx([0.5, 0.3])
