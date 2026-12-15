"""Database constraints on the Phase 4 tables (test-only SYNTHETIC rows)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from app.models.data_source import find_secret_like_keys
from tests.conftest import insert_run


def execute(engine: Engine, sql: str, **params: Any) -> Any:
    with engine.begin() as connection:
        return connection.execute(text(sql), params)


@pytest.fixture
def ids(db: Engine) -> dict[str, int]:
    run = insert_run(db)
    security = execute(
        db, "INSERT INTO securities (symbol, currency) VALUES ('SYNTH-A', 'USD') RETURNING id"
    ).scalar_one()
    source = execute(db, "SELECT id FROM data_sources WHERE code = 'price_csv_import'").scalar_one()
    portfolio = execute(
        db, "INSERT INTO portfolios (name) VALUES ('Synthetic') RETURNING id"
    ).scalar_one()
    return {"run": run, "security": security, "source": source, "portfolio": portfolio}


def insert_price(db: Engine, ids: dict[str, int], **values: Any) -> None:
    row = {"open": None, "high": None, "low": None, "close": 10, "adj_close": None,
           "price_date": "2024-01-02", **values}  # fmt: skip
    execute(
        db,
        "INSERT INTO market_prices (security_id, price_date, data_source_id, open, high, low,"
        " close, adj_close, currency, ingestion_run_id, retrieved_at) VALUES (:security,"
        " :price_date, :source, :open, :high, :low, :close, :adj_close, 'USD', :run, now())",
        security=ids["security"],
        source=ids["source"],
        run=ids["run"],
        **row,
    )


def test_valid_price_is_accepted_once_per_source(db: Engine, ids: dict[str, int]) -> None:
    insert_price(db, ids, open=10, high=11, low=9)
    with pytest.raises(IntegrityError):
        insert_price(db, ids)


@pytest.mark.parametrize(
    "values",
    [
        {"close": 0},
        {"close": -1},
        {"high": 9, "low": 11},
        {"high": 9, "low": 8},  # close 10 above high
        {"open": 12, "high": 11, "low": 9},
        {"adj_close": 0},
    ],
)
def test_impossible_prices_are_rejected(
    db: Engine, ids: dict[str, int], values: dict[str, Any]
) -> None:
    with pytest.raises(IntegrityError):
        insert_price(db, ids, **values)


@pytest.mark.parametrize("symbol", ["", "lower", "SPACE X", "TOO-LONG-SYMBOL-NAME", "-LEADING"])
def test_symbol_format(db: Engine, symbol: str) -> None:
    with pytest.raises(IntegrityError):
        execute(db, "INSERT INTO securities (symbol) VALUES (:s)", s=symbol)


@pytest.mark.parametrize(
    "columns",
    [
        "txn_type => 'buy', quantity => 1",  # no price
        "txn_type => 'buy', price => 1",  # no quantity
        "txn_type => 'sell', quantity => 1, price => 1, amount => 1",
        "txn_type => 'deposit', amount => 1, security_id => :security",
        "txn_type => 'deposit', amount => 0",
        "txn_type => 'withdrawal', amount => 1, fees => 1",
        "txn_type => 'dividend', amount => 1",  # no security
        "txn_type => 'split', security_id => :security, split_ratio => 1",
        "txn_type => 'fee', amount => 1, quantity => 1",
        "txn_type => 'transfer', amount => 1",
        "txn_type => 'deposit', amount => 1, voided_at => now()",  # no reason
        "txn_type => 'deposit', amount => 1, currency => 'EUR'",
    ],
)
def test_transaction_columns_must_match_type(db: Engine, ids: dict[str, int], columns: str) -> None:
    pairs = dict(part.split(" => ") for part in columns.split(", "))
    names = ", ".join(["portfolio_id", "trade_date", *pairs])
    values = ", ".join([":portfolio", "'2024-01-02'", *pairs.values()])
    with pytest.raises(IntegrityError):
        execute(
            db,
            f"INSERT INTO portfolio_transactions ({names}) VALUES ({values})",
            portfolio=ids["portfolio"],
            security=ids["security"],
        )


def test_valid_transactions_and_cascade(db: Engine, ids: dict[str, int]) -> None:
    execute(
        db,
        "INSERT INTO portfolio_transactions (portfolio_id, txn_type, trade_date, security_id,"
        " quantity, price, fees) VALUES (:p, 'buy', '2024-01-02', :s, 1.5, 10, 0.5)",
        p=ids["portfolio"],
        s=ids["security"],
    )
    with pytest.raises(IntegrityError):  # a traded security cannot be deleted
        execute(db, "DELETE FROM securities WHERE id = :s", s=ids["security"])
    execute(db, "DELETE FROM portfolios WHERE id = :p", p=ids["portfolio"])
    assert execute(db, "SELECT count(*) FROM portfolio_transactions").scalar_one() == 0


def test_portfolio_names_are_unique_ignoring_case(db: Engine, ids: dict[str, int]) -> None:
    with pytest.raises(IntegrityError):
        execute(db, "INSERT INTO portfolios (name) VALUES ('SYNTHETIC')")
    with pytest.raises(IntegrityError):
        execute(db, "INSERT INTO portfolios (name, base_currency) VALUES ('Euro', 'EUR')")


def test_corporate_action_values_match_type(db: Engine, ids: dict[str, int]) -> None:
    for values in ("'split', 1, NULL", "'split', NULL, 1", "'cash_dividend', NULL, 0"):
        with pytest.raises(IntegrityError):
            execute(
                db,
                "INSERT INTO corporate_actions (security_id, data_source_id, action_type,"
                f" split_ratio, cash_amount, ex_date, retrieved_at) VALUES (:s, :d, {values},"
                " '2024-01-02', now())",
                s=ids["security"],
                d=ids["source"],
            )


def test_price_sources_are_registered_without_credentials(db: Engine) -> None:
    rows = execute(
        db,
        "SELECT code, enabled, source_type, configuration FROM data_sources"
        " WHERE source_type = 'market_prices' ORDER BY code",
    ).all()
    assert [(r[0], r[1]) for r in rows] == [
        ("demo_synthetic", True),
        ("price_csv_import", True),
        ("tiingo", True),
    ]
    configs = {row[0]: row[3] for row in rows}
    for config in configs.values():
        assert find_secret_like_keys(config) == []
    # Third-party and user-supplied prices are never redistributed; the generated demo prices
    # are FinSight's own and are labelled synthetic (migration 0007).
    assert configs["tiingo"]["redistribution_allowed"] is False
    assert configs["price_csv_import"]["redistribution_allowed"] is False
    assert configs["price_csv_import"]["user_provided"] is True
    assert configs["demo_synthetic"]["redistribution_allowed"] is True
    assert configs["demo_synthetic"]["synthetic"] is True
    assert configs["demo_synthetic"]["user_provided"] is False


def test_price_run_types_and_subject_types_are_allowed(db: Engine, ids: dict[str, int]) -> None:
    execute(db, "UPDATE ingestion_runs SET run_type = 'price_import' WHERE id = :r", r=ids["run"])
    execute(
        db,
        "INSERT INTO validation_results (ingestion_run_id, validation_type, status, message,"
        " subject_type, security_id) VALUES (:r, 'price_gap', 'warning', 'x', 'market_price', :s)",
        r=ids["run"],
        s=ids["security"],
    )
    with pytest.raises(IntegrityError):
        execute(
            db, "UPDATE ingestion_runs SET run_type = 'price_magic' WHERE id = :r", r=ids["run"]
        )
