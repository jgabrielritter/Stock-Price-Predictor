"""Forecasting core (docs/FINANCIAL_METHODOLOGY.md §6), checked against hand-computed values.

Every series here is invented. The Holt-Winters examples use y(t) = 10 + t + s(t mod 4) with
s = (2, −1, 0, −1): a linear trend plus a fixed seasonal pattern, which an undamped model
continues exactly.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import pytest

from app.forecasting import evaluation as ev
from app.forecasting.levels import (
    HistoryTooShortError,
    HoltWinters,
    HoltWintersState,
    RidgeSeasonalLags,
    SeasonalNaive,
    SeasonalNaiveDrift,
    holt_winters_initial,
    holt_winters_path,
    holt_winters_run,
)
from app.forecasting.linear import SingularSystemError, fit_ridge, solve
from app.forecasting.returns import (
    WARMUP,
    HistoricalMean,
    ReturnsTooShortError,
    RidgeMomentum,
    ZeroReturn,
    horizon_return,
    momentum_features,
)
from app.forecasting.scenarios import adjusted_path, sensitivity

PATTERN = (2.0, -1.0, 0.0, -1.0)


def trend_season(n: int) -> list[float]:
    return [10.0 + t + PATTERN[t % 4] for t in range(n)]


# ---------------------------------------------------------------------------- linear


def test_solve_two_by_two() -> None:
    # 2x + y = 3, x + 3y = 5  →  x = 0.8, y = 1.4
    x = solve([[2, 1], [1, 3]], [3, 5])
    assert x == pytest.approx([0.8, 1.4])


def test_solve_pivots_a_zero_diagonal() -> None:
    assert solve([[0, 1], [1, 0]], [2, 3]) == pytest.approx([3.0, 2.0])


def test_solve_refuses_a_singular_system() -> None:
    with pytest.raises(SingularSystemError):
        solve([[1, 2], [2, 4]], [1, 2])


def test_ridge_without_penalty_recovers_the_line() -> None:
    model = fit_ridge([[1], [2], [3]], [2, 4, 6], alpha=0)
    assert model.predict([4]) == pytest.approx(8.0)


def test_ridge_shrinks_the_slope_by_n_over_n_plus_alpha() -> None:
    # Standardized x has Σz² = n = 3, so the slope 2 becomes 2·3/(3 + λ) = 1.5 for λ = 1:
    # ŷ(x) = 4 + 6(x − 2)/(3 + λ).
    model = fit_ridge([[1], [2], [3]], [2, 4, 6], alpha=1)
    assert model.predict([4]) == pytest.approx(7.0)
    assert model.means == (2.0,)
    assert model.scales[0] == pytest.approx(math.sqrt(2 / 3))


def test_ridge_ignores_a_constant_feature() -> None:
    model = fit_ridge([[1, 5], [2, 5], [3, 5]], [2, 4, 6], alpha=1)
    assert model.coefficients[1] == 0.0
    assert model.predict([4, 99]) == pytest.approx(7.0)


# ---------------------------------------------------------------------------- level baselines


def test_seasonal_naive_repeats_last_year() -> None:
    fit = SeasonalNaive().forecast([1, 2, 3, 4, 5, 6, 7, 8], 6)
    assert fit.path == [5, 6, 7, 8, 5, 6]


def test_seasonal_naive_drift_adds_the_mean_yearly_change_per_year_ahead() -> None:
    history = [10, 20, 30, 40, 12, 22, 32, 42]  # every year-over-year change is 2
    fit = SeasonalNaiveDrift().forecast(history, 5)
    assert fit.path == [14, 24, 34, 44, 16]
    assert fit.params == {"drift_per_year": 2.0}


def test_forecasters_refuse_short_histories() -> None:
    with pytest.raises(HistoryTooShortError, match="at least 5 quarters"):
        SeasonalNaiveDrift().forecast([1, 2, 3, 4], 1)
    with pytest.raises(HistoryTooShortError, match="at least 12"):
        HoltWinters().forecast(trend_season(11), 1)


# ---------------------------------------------------------------------------- Holt-Winters


def test_holt_winters_initial_states() -> None:
    # Season means 11.5 and 15.5 → b = 1; level at the end of season 1 = 11.5 + 1.5 = 13;
    # sᵢ = yᵢ − (11.5 + (i − 1.5)) recovers the pattern.
    level, trend, seasons = holt_winters_initial(trend_season(8))
    assert (level, trend) == (13.0, 1.0)
    assert seasons == list(PATTERN)


def test_holt_winters_one_step_by_hand() -> None:
    # After 8 exact values: l = 17, b = 1, s(4) = 2. Then y(8) = 21 instead of 20: e = 1,
    # l = 17 + 1 + 0.5 = 18.5, b = 1 + 0.1 = 1.1, s(8) = 2 + 0.2 = 2.2.
    history = [*trend_season(8), 21.0]
    state = holt_winters_run(history, alpha=0.5, beta=0.1, gamma=0.2, phi=1.0)
    assert state.level == pytest.approx(18.5)
    assert state.trend == pytest.approx(1.1)
    assert state.seasons == pytest.approx((-1.0, 0.0, -1.0, 2.2))
    assert state.sse == pytest.approx(1.0)
    path = holt_winters_path(state, 1.0, 4)
    # ŷ(T+1) = 18.5 + 1.1 − 1 = 18.6; ŷ(T+4) = 18.5 + 4.4 + 2.2 = 25.1
    assert path == pytest.approx([18.6, 20.7, 20.8, 25.1])


def test_holt_winters_damping_sums_the_powers_of_phi() -> None:
    state = HoltWintersState(level=100.0, trend=10.0, seasons=(0.0, 0.0, 0.0, 0.0), sse=0, steps=0)
    # φ = 0.9: 100 + 0.9·10, then 100 + (0.9 + 0.81)·10
    assert holt_winters_path(state, 0.9, 2) == pytest.approx([109.0, 117.1])


def test_holt_winters_continues_an_exact_trend_and_season() -> None:
    fit = HoltWinters().forecast(trend_season(12), 5)
    assert fit.path == pytest.approx(trend_season(17)[12:])  # 24, 22, 24, 24, 28
    # Every undamped combination fits exactly; the first in grid order is kept.
    assert fit.params == {"alpha": 0.1, "beta": 0.0, "gamma": 0.0, "phi": 1.0}


# ---------------------------------------------------------------------------- ridge on lags


def test_ridge_seasonal_lags_with_a_constant_yearly_change() -> None:
    # Year-over-year change is always 3, so every feature is constant: ẑ = 3 and each
    # forecast is the same quarter of the previous year plus 3.
    history = [10, 20, 30, 40, 13, 23, 33, 43, 16, 26, 36, 46]
    fit = RidgeSeasonalLags().forecast(history, 6)
    assert fit.path == pytest.approx([19, 29, 39, 49, 22, 32])
    assert fit.params["training_rows"] == 4


# ---------------------------------------------------------------------------- returns


def test_horizon_return_and_features() -> None:
    returns = [0.01 * i for i in range(70)]
    assert horizon_return(returns, 2, 3) == pytest.approx(0.03 + 0.04 + 0.05)
    # Means over 1, 5, 21 and 63 days ending at index 69 (values 0.69, mean of 0.65..0.69, …)
    assert momentum_features(returns, 69) == pytest.approx([0.69, 0.67, 0.59, 0.38])
    with pytest.raises(ValueError, match="past the last return"):
        horizon_return(returns, 67, 3)


def test_return_baselines() -> None:
    assert ZeroReturn().forecast([0.5, -0.2], 21).value == 0.0
    assert HistoricalMean().forecast([0.01, 0.03], 5).value == pytest.approx(0.1)


def test_ridge_momentum_on_constant_returns_forecasts_h_times_the_return() -> None:
    returns = [0.001] * (WARMUP + 60 + 21)
    fit = RidgeMomentum().forecast(returns, 21)
    assert fit.value == pytest.approx(0.021)
    assert fit.params["training_rows"] == 60


def test_ridge_momentum_never_trains_on_a_window_ending_after_the_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, list[float]] = {}
    from app.forecasting import returns as module
    from app.forecasting.linear import Ridge, fit_ridge

    def spy(rows: Sequence[Sequence[float]], targets: Sequence[float], alpha: float) -> Ridge:
        seen["targets"] = list(targets)
        return fit_ridge(rows, targets, alpha)

    monkeypatch.setattr(module, "fit_ridge", spy)
    returns = [float(i) for i in range(WARMUP + 60 + 5)]
    RidgeMomentum().forecast(returns, 5)
    origin = len(returns) - 1
    # The last training target is r(origin−4) + … + r(origin): it ends exactly at the origin.
    assert seen["targets"][-1] == sum(returns[origin - 4 : origin + 1])


def test_ridge_momentum_refuses_short_series() -> None:
    with pytest.raises(ReturnsTooShortError, match="at least 143"):
        RidgeMomentum().forecast([0.0] * 142, 21)


# ---------------------------------------------------------------------------- evaluation


def test_quantile_type_7() -> None:
    assert ev.quantile([4, 1, 3, 2], 0.1) == pytest.approx(1.3)
    assert ev.quantile([4, 1, 3, 2], 0.5) == pytest.approx(2.5)


def test_seasonal_naive_backtest_scores_by_hand() -> None:
    # Each year is the previous one plus 1, so seasonal naive is always 1 too low.
    final = [10, 20, 30, 40, 11, 21, 31, 41, 12]
    origins = ev.level_origins(final, 5)
    assert [o.index for o in origins] == [4, 5, 6, 7]
    records = ev.backtest_levels(final, origins, 2, [SeasonalNaive()])
    assert [(r.origin, r.step, r.forecast, r.actual) for r in records] == [
        (4, 1, 20, 21), (4, 2, 30, 31),
        (5, 1, 30, 31), (5, 2, 40, 41),
        (6, 1, 40, 41), (6, 2, 11, 12),
        (7, 1, 11, 12),
    ]  # fmt: skip
    floor = ev.mape_floor(final)  # 0.05 × 24 = 1.2: every actual qualifies
    assert floor == pytest.approx(1.2)
    score = ev.score(records, "seasonal_naive", floor)
    assert (score.forecasts, score.origins) == (7, 4)
    assert (score.mae, score.rmse, score.bias, score.mase) == (1.0, 1.0, -1.0, 1.0)
    expected_mape = sum(1 / a for a in (21, 31, 31, 41, 41, 12, 12)) / 7
    assert score.mape == pytest.approx(expected_mape)


def test_mape_is_not_meaningful_near_zero() -> None:
    records = [ev.Record("m", 0, 1, 1.0, 0.01, 1.0), ev.Record("m", 1, 1, 1.0, 10.0, 1.0)]
    score = ev.score(records, "m", ev.mape_floor([0.01, 10.0]))
    assert score.mape is None
    assert score.mape_note is not None and "Not meaningful" in score.mape_note


def test_backtests_use_the_history_known_at_each_origin() -> None:
    final = [10, 20, 30, 40, 11]
    restated_later = ev.Origin(3, (10.0, 25.0, 30.0, 40.0))  # Q2 was first filed as 25
    records = ev.backtest_levels(final, [restated_later], 2, [SeasonalNaive()])
    assert [(r.step, r.forecast) for r in records] == [(1, 10.0)]
    # The vintage, not the final series, feeds the scale: |40−…| has no lag-4 pair here.
    assert records[0].scale is None


def test_return_backtest_by_hand() -> None:
    returns = [0.01] * 10
    records = ev.backtest_returns(returns, 2, [ZeroReturn(), HistoricalMean()], first_origin=3)
    zero = [r for r in records if r.series == "zero_return"]
    assert [r.origin for r in zero] == [3, 5, 7]
    assert all(r.actual == pytest.approx(0.02) and r.scale == pytest.approx(0.02) for r in zero)
    score = ev.score(records, "zero_return", None)
    assert score.mae == pytest.approx(0.02)
    assert score.mase == pytest.approx(1.0)
    assert score.mape is None and score.mape_note is not None
    assert ev.score(records, "historical_mean", None).mae == pytest.approx(0.0)


def _score(series: str, mae: float, n: int = 10) -> ev.Score:
    return ev.Score(series, n, n, mae, mae, 0.0, None, None, None)


def test_verdict() -> None:
    baselines = [_score("seasonal_naive", 2.0), _score("seasonal_naive_drift", 1.5)]
    assert ev.verdict(_score("holt_winters", 1.0), baselines).status == "beats_baselines"
    lost = ev.verdict(_score("holt_winters", 1.5), baselines)
    assert lost.status == "does_not_beat_baseline"
    assert lost.not_beaten == ("seasonal_naive_drift",)
    short = ev.verdict(_score("holt_winters", 0.1, n=7), baselines)
    assert short.status == "not_enough_evaluation"


def test_empirical_interval_from_backtest_errors() -> None:
    errors = [-4, -3, -2, -1, 0, 1, 2, 3, 4, 5]  # forecast − actual at step 1
    records = [ev.Record("m", i, 1, 100.0 + e, 100.0, None) for i, e in enumerate(errors)]
    records += [ev.Record("m", i, 2, 1.0, 1.0, None) for i in range(7)]  # too few at step 2
    offsets = ev.interval_offsets(records, "m")
    # 90th percentile of errors 4.1, 10th −3.1: actual ∈ [point − 4.1, point + 3.1]
    assert set(offsets) == {1}
    assert offsets[1].low == pytest.approx(-4.1)
    assert offsets[1].high == pytest.approx(3.1)
    assert offsets[1].errors == 10


# ---------------------------------------------------------------------------- scenarios


def test_scenarios_raise_values_and_shrink_losses() -> None:
    path = adjusted_path([100.0, -50.0], 10.0)
    assert path[0] == pytest.approx(100 * 1.1**0.25)
    assert path[1] == pytest.approx(-50 + 50 * (1.1**0.5 - 1))
    assert adjusted_path([100.0, -50.0], 0.0) == [100.0, -50.0]
    with pytest.raises(ValueError, match="±50"):
        adjusted_path([1.0], 60.0)


def test_one_way_sensitivity() -> None:
    rows = sensitivity([100.0, 100.0, 100.0, 100.0])
    assert [r.growth_pp for r in rows] == [-10, -5, 0, 5, 10]
    middle = rows[2]
    assert (middle.final_value, middle.total) == (100.0, 400.0)
    assert rows[4].final_value == pytest.approx(110.0)  # four quarters = one year at +10%


@pytest.mark.parametrize("seed", range(5))
def test_on_a_random_walk_the_model_is_not_reported_to_beat_the_random_walk(seed: int) -> None:
    """The legacy audit's lesson (PROJECT_AUDIT.md §5): on a SYNTHETIC random walk the best
    forecast of a future return is about zero, and an honest backtest must say so."""
    import random

    from app.forecasting.returns import RETURN_BASELINES, RETURN_MODELS

    rng = random.Random(seed)
    returns = [rng.gauss(0.0003, 0.015) for _ in range(750)]
    model = RETURN_MODELS["ridge_momentum"]
    records = ev.backtest_returns(returns, 21, [model, *RETURN_BASELINES], first_origin=252)
    scores = [ev.score(records, f.name, None) for f in (model, *RETURN_BASELINES)]
    assert scores[0].forecasts >= ev.MIN_FORECASTS
    assert ev.verdict(scores[0], scores[1:]).status == "does_not_beat_baseline"
