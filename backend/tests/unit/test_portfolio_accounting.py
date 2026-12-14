"""Portfolio accounting against hand-computed expectations. All prices are SYNTHETIC.

Worked example (FIFO, then average cost), every figure computed by hand:

| # | Date | Transaction | Cash after |
|---|---|---|---|
| 1 | 2024-01-02 | deposit 10,000 | 10,000 |
| 2 | 2024-01-02 | buy 10 @ 100, fee 5 (lot cost 1,005) | 8,995 |
| 3 | 2024-01-03 | buy 10 @ 110, fee 5 (lot cost 1,105) | 7,890 |
| 4 | 2024-01-04 | sell 15 @ 120, fee 6 (net proceeds 1,794) | 9,684 |
| 5 | 2024-01-05 | dividend 10 | 9,694 |
| 6 | 2024-01-08 | split 2-for-1 | 9,694 |
| 7 | 2024-01-09 | fee 4 | 9,690 |
| 8 | 2024-01-09 | withdrawal 1,000 | 8,690 |

FIFO relieves lot 1 (1,005) and half of lot 2 (552.50): basis 1,557.50, realized 236.50; 5
shares remain at 552.50, which the split makes 10 shares at 55.25. Average cost: 20 shares at
2,110 (105.50 each); selling 15 relieves 1,582.50, realized 211.50; 5 shares remain at 527.50,
then 10 at 52.75. At a close of 60 the position is worth 600 and the portfolio 9,290.
Check: 9,290 − 10,000 deposited + 1,000 withdrawn = 290 = realized + unrealized + dividends −
the stand-alone fee, for either method (236.50 + 47.50 + 10 − 4 = 211.50 + 72.50 + 10 − 4).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.portfolio.accounting import (
    LedgerEntry,
    LedgerError,
    PricePoint,
    PriceSeries,
    performance,
    replay,
    value_holdings,
)

D = Decimal
A = "SYNTH-A"
IDX = "SYNTH-IDX"


def entry(n: int, kind: str, day: str, **values: str) -> LedgerEntry:
    symbol = values.pop("symbol", None)
    return LedgerEntry(
        id=n,
        txn_type=kind,
        trade_date=date.fromisoformat(day),
        symbol=symbol,
        **{k: D(v) for k, v in values.items()},
    )


WORKED = [
    entry(1, "deposit", "2024-01-02", amount="10000"),
    entry(2, "buy", "2024-01-02", symbol=A, quantity="10", price="100", fees="5"),
    entry(3, "buy", "2024-01-03", symbol=A, quantity="10", price="110", fees="5"),
    entry(4, "sell", "2024-01-04", symbol=A, quantity="15", price="120", fees="6"),
    entry(5, "dividend", "2024-01-05", symbol=A, amount="10"),
    entry(6, "split", "2024-01-08", symbol=A, split_ratio="2"),
    entry(7, "fee", "2024-01-09", amount="4"),
    entry(8, "withdrawal", "2024-01-09", amount="1000"),
]
PRICE_60 = {A: PriceSeries([PricePoint(date(2024, 1, 9), D("60"))])}


@pytest.mark.parametrize(
    ("method", "realized", "basis", "average", "unrealized"),
    [
        ("fifo", "236.5", "552.5", "55.25", "47.5"),
        ("average_cost", "211.5", "527.5", "52.75", "72.5"),
    ],
)
def test_worked_example(
    method: str, realized: str, basis: str, average: str, unrealized: str
) -> None:
    state = replay(WORKED, method)  # type: ignore[arg-type]
    assert state.cash == D("8690")
    valuation = value_holdings(state, PRICE_60, date(2024, 1, 9))
    (holding,) = valuation.holdings
    assert holding.quantity == D("10")
    assert holding.cost_basis == D(basis)
    assert holding.average_cost == D(average)
    assert holding.market_value == D("600")
    assert holding.unrealized_pnl == D(unrealized)
    assert holding.realized_pnl == D(realized)
    assert holding.dividends == D("10")
    assert valuation.total_value == D("9290")
    assert valuation.fees == D("20")  # 5 + 5 + 6 trading, 4 stand-alone
    assert valuation.deposits == D("10000") and valuation.withdrawals == D("1000")
    total_pnl = valuation.realized_pnl + valuation.unrealized_pnl + valuation.dividends - D("4")
    assert total_pnl == valuation.total_value - valuation.deposits + valuation.withdrawals


def test_replay_through_a_date_stops_there() -> None:
    state = replay(WORKED, "fifo", through=date(2024, 1, 3))
    assert state.position(A).quantity == D("20")
    assert state.cash == D("7890")


def test_fifo_partial_lot_keeps_the_remaining_cost_exact() -> None:
    ledger = [
        entry(1, "deposit", "2024-01-02", amount="100"),
        entry(2, "buy", "2024-01-02", symbol=A, quantity="3", price="10"),
        entry(3, "sell", "2024-01-03", symbol=A, quantity="1", price="10"),
    ]
    state = replay(ledger, "fifo")
    assert state.position(A).cost_basis == D("20")
    assert state.position(A).realized_pnl == D("0")


def test_closed_position_moves_to_closed_list() -> None:
    ledger = [
        entry(1, "deposit", "2024-01-02", amount="1000"),
        entry(2, "buy", "2024-01-02", symbol=A, quantity="5", price="100"),
        entry(3, "sell", "2024-01-03", symbol=A, quantity="5", price="90", fees="1"),
    ]
    valuation = value_holdings(replay(ledger, "fifo"), {}, date(2024, 1, 3))
    assert valuation.holdings == []
    assert [p.symbol for p in valuation.closed] == [A]
    assert valuation.realized_pnl == D("-51")
    assert valuation.total_value == D("949")


def test_selling_more_than_held_is_a_ledger_error() -> None:
    ledger = [
        entry(1, "buy", "2024-01-02", symbol=A, quantity="5", price="1"),
        entry(2, "sell", "2024-01-03", symbol=A, quantity="5.00000001", price="1"),
    ]
    with pytest.raises(LedgerError) as excinfo:
        replay(ledger, "fifo")
    assert excinfo.value.issue.code == "sell_exceeds_holding"
    assert excinfo.value.issue.transaction_id == 2


def test_same_day_order_follows_entry_id() -> None:
    # A sell entered after the buy on the same day applies after it.
    ledger = [
        entry(2, "sell", "2024-01-02", symbol=A, quantity="1", price="1"),
        entry(1, "buy", "2024-01-02", symbol=A, quantity="1", price="1"),
    ]
    assert replay(ledger, "fifo").position(A).quantity == D("0")


def test_split_needs_a_holding() -> None:
    with pytest.raises(LedgerError, match="no shares"):
        replay([entry(1, "split", "2024-01-02", symbol=A, split_ratio="3")], "fifo")


def test_reverse_split_divides_quantity_and_keeps_basis() -> None:
    ledger = [
        entry(1, "deposit", "2024-01-02", amount="1000"),
        entry(2, "buy", "2024-01-02", symbol=A, quantity="100", price="2"),
        entry(3, "split", "2024-01-03", symbol=A, split_ratio="0.1"),
    ]
    position = replay(ledger, "average_cost").position(A)
    assert position.quantity == D("10.0")
    assert position.cost_basis == D("200")


def test_unpriced_position_is_excluded_from_totals() -> None:
    ledger = [
        entry(1, "deposit", "2024-01-02", amount="1000"),
        entry(2, "buy", "2024-01-02", symbol=A, quantity="1", price="100"),
        entry(3, "buy", "2024-01-02", symbol="SYNTH-B", quantity="1", price="50"),
    ]
    valuation = value_holdings(
        replay(ledger, "fifo"),
        {A: PriceSeries([PricePoint(date(2024, 1, 2), D("120"))])},
        date(2024, 1, 20),
    )
    assert valuation.unpriced == ["SYNTH-B"]
    assert valuation.market_value == D("120")
    assert valuation.cost_basis == D("100")  # priced positions only
    assert valuation.total_value == D("970")
    priced = next(h for h in valuation.holdings if h.symbol == A)
    assert priced.price_stale  # 18 days old


def test_negative_cash_is_recorded() -> None:
    state = replay([entry(1, "buy", "2024-01-02", symbol=A, quantity="1", price="5")], "fifo")
    assert state.first_negative_cash == date(2024, 1, 2)
    assert state.cash == D("-5")


# ------------------------------------------------------------------------ performance

STOCK = PriceSeries(
    [
        PricePoint(date(2024, 1, 2), D("100")),
        PricePoint(date(2024, 1, 3), D("110")),
        PricePoint(date(2024, 1, 4), D("99")),
        PricePoint(date(2024, 1, 5), D("108.9")),
    ]
)
BENCH = PriceSeries(
    [
        PricePoint(date(2024, 1, 1), D("199"), D("200")),
        PricePoint(date(2024, 1, 2), D("201"), D("202")),
        PricePoint(date(2024, 1, 4), D("197"), D("198")),
        PricePoint(date(2024, 1, 5), D("209"), D("210")),
    ]
)
FLOWS = [
    entry(1, "deposit", "2024-01-02", amount="1000"),
    entry(2, "buy", "2024-01-02", symbol=A, quantity="10", price="100"),
    entry(3, "deposit", "2024-01-04", amount="1100"),
]


def test_daily_twr_chain_links_with_flows_at_start_of_day() -> None:
    """Values 1000, 1100, 2090, 2189; flows 1000 then 1100.
    r = 1000/1000−1 = 0; 1100/1000−1 = 0.10; 2090/(1100+1100)−1 = −0.05; 2189/2090−1.
    Growth 1.10 × 0.95 × 2189/2090 = 1.0945, so TWR = 9.45%."""
    result = performance(FLOWS, "fifo", {A: STOCK}, date(2024, 1, 5), BENCH)
    assert result.status == "available"
    assert [p.value for p in result.points] == [D("1000"), D("1100"), D("2090"), D("2189.0")]
    assert [p.net_flow for p in result.points] == [D("1000"), D("0"), D("1100"), D("0")]
    assert result.points[1].daily_return == D("0.1")
    assert result.points[2].daily_return == D("-0.05")
    assert result.twr == D("0.0945")
    assert result.twr_annualized is None  # under a year: not annualized
    assert result.end_value == D("2189.0")
    assert result.net_external_flows == D("2100")


def test_benchmark_uses_adjusted_close_from_the_day_before_start() -> None:
    result = performance(FLOWS, "fifo", {A: STOCK}, date(2024, 1, 5), BENCH)
    assert result.benchmark_basis == "adjusted_close"
    # Base: adj close 200 on 2024-01-01. 2024-01-03 has no benchmark price: carried from 01-02.
    assert [p.benchmark_cumulative_return for p in result.points] == [
        D("0.01"),
        D("0.01"),
        D("-0.01"),
        D("0.05"),
    ]
    assert result.benchmark_return == D("0.05")


def test_benchmark_without_adjusted_close_is_a_labelled_price_return() -> None:
    plain = PriceSeries([PricePoint(p.price_date, p.close) for p in BENCH.points])
    result = performance(FLOWS, "fifo", {A: STOCK}, date(2024, 1, 5), plain)
    assert result.benchmark_basis == "close"
    assert result.benchmark_return == D("209") / D("199") - 1
    assert result.benchmark_reason and "price return" in result.benchmark_reason


def test_one_year_xirr_and_annualized_twr_equal_the_simple_return() -> None:
    ledger = [
        entry(1, "deposit", "2023-01-02", amount="1000"),
        entry(2, "buy", "2023-01-02", symbol=A, quantity="10", price="100"),
    ]
    prices = {
        A: PriceSeries(
            [PricePoint(date(2023, 1, 2), D("100")), PricePoint(date(2024, 1, 2), D("110"))]
        )
    }
    result = performance(ledger, "fifo", prices, date(2024, 1, 2))
    assert result.twr == D("0.1")
    assert result.twr_annualized is not None
    assert abs(result.twr_annualized - D("0.1")) < D("1e-20")
    assert result.xirr is not None and abs(result.xirr - D("0.1")) < D("1e-9")


def test_xirr_weights_money_by_time() -> None:
    ledger = [
        entry(1, "deposit", "2023-01-02", amount="1000"),
        entry(2, "buy", "2023-01-02", symbol=A, quantity="10", price="100"),
        entry(3, "deposit", "2023-07-03", amount="500"),
    ]
    prices = {
        A: PriceSeries(
            [
                PricePoint(date(2023, 1, 2), D("100")),
                PricePoint(date(2023, 7, 3), D("105")),
                PricePoint(date(2024, 1, 2), D("120")),
            ]
        )
    }
    result = performance(ledger, "fifo", prices, date(2024, 1, 2))
    assert result.end_value == D("1700")  # 10 × 120 + 500 cash
    assert result.xirr is not None
    # The solved rate zeroes the NPV: −1000 − 500/(1+r)^(182/365) + 1700/(1+r)^(365/365).
    r = result.xirr
    npv = -D(1000) - D(500) / (1 + r) ** (D(182) / 365) + D(1700) / (1 + r)
    assert abs(npv) < D("1e-6")
    # TWR: the deposit arrives at the start of 2023-07-03, so that day's return is
    # 1550 / (1000 + 500) − 1, then 1700 / 1550 − 1. Chained: 1700 / 1500 − 1 = 2/15.
    assert result.twr == (D(1550) / D(1500)) * (D(1700) / D(1550)) - 1
    assert abs(result.twr - D(2) / D(15)) < D("1e-25")
    # The 500 sat in cash, so the money-weighted rate is below the 20% the stock earned.
    assert D("0.13") < r < D("0.20")
    assert result.benchmark_reason == "No benchmark is set for this portfolio."


def test_xirr_is_not_shown_for_short_periods() -> None:
    result = performance(FLOWS, "fifo", {A: STOCK}, date(2024, 1, 5))
    assert result.xirr is None
    assert result.xirr_reason is not None and "30 days" in result.xirr_reason


def test_missing_price_while_held_makes_performance_unavailable() -> None:
    late = PriceSeries([PricePoint(date(2024, 1, 3), D("110"))])
    result = performance(FLOWS, "fifo", {A: late}, date(2024, 1, 5))
    assert result.status == "unavailable"
    assert result.reason == "missing_price"
    assert result.detail is not None and "2024-01-02" in result.detail


def test_negative_cash_makes_performance_unavailable() -> None:
    ledger = [entry(1, "buy", "2024-01-02", symbol=A, quantity="1", price="100")]
    result = performance(ledger, "fifo", {A: STOCK}, date(2024, 1, 5))
    assert (result.status, result.reason) == ("unavailable", "negative_cash")


def test_value_without_capital_is_unavailable() -> None:
    ledger = [
        entry(1, "deposit", "2024-01-02", amount="100"),
        entry(2, "withdrawal", "2024-01-03", amount="100"),
        entry(3, "dividend", "2024-01-04", symbol=A, amount="1"),
    ]
    result = performance(ledger, "fifo", {}, date(2024, 1, 4))
    assert result.reason == "no_capital"


def test_empty_ledger() -> None:
    assert performance([], "fifo", {}, date(2024, 1, 4)).reason == "no_transactions"
