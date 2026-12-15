"""Create, inspect and remove the demo portfolio and its synthetic prices.

Only rows that belong to the demo are touched: portfolios flagged ``is_demo``, prices from the
``demo_synthetic`` source, and ``DEMO-*`` securities left without prices or transactions. The
owner's portfolios, prices and SEC data are never changed.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import ROUND_DOWN, Decimal

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.demo.synthetic import BENCHMARK, SECURITIES, SOURCE_CODE, DemoPriceProvider
from app.market_data.pipeline import PricePipeline
from app.models import (
    Company,
    DataSource,
    MarketPrice,
    Portfolio,
    PortfolioTransaction,
    Security,
)
from app.schemas.portfolios import PortfolioIn, TransactionIn
from app.services import portfolios as portfolio_service

DEMO_NAME = "Demo portfolio (SYNTHETIC)"
DEMO_DESCRIPTION = (
    "A demo on invented securities (DEMO-*) with prices FinSight generated. Not market data, "
    "not a real account and not investment advice."
)
SYMBOL_PREFIX = "DEMO-"
WHOLE = Decimal("1")
CENTS = Decimal("0.01")


class DemoError(Exception):
    """The demo cannot be seeded or removed as asked; nothing was changed."""


@dataclass
class DemoStatus:
    demo_prices: int = 0
    first_date: date | None = None
    last_date: date | None = None
    securities: list[str] = field(default_factory=list)
    portfolios: list[dict[str, object]] = field(default_factory=list)
    companies: int = 0

    def as_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["first_date"] = self.first_date.isoformat() if self.first_date else None
        data["last_date"] = self.last_date.isoformat() if self.last_date else None
        return data


def _source_id(session: Session) -> int:
    source_id = session.scalar(select(DataSource.id).where(DataSource.code == SOURCE_CODE))
    if source_id is None:
        raise DemoError(
            f"The {SOURCE_CODE} data source is missing. Run 'alembic upgrade head' first."
        )
    return source_id


def _check_collisions(session: Session) -> None:
    """A DEMO-* symbol with prices from any other source is not ours: refuse to mix them."""
    source_id = _source_id(session)
    foreign = session.scalars(
        select(Security.symbol)
        .join(MarketPrice, MarketPrice.security_id == Security.id)
        .where(Security.symbol.like(f"{SYMBOL_PREFIX}%"), MarketPrice.data_source_id != source_id)
        .distinct()
    ).all()
    if foreign:
        raise DemoError(
            f"{', '.join(sorted(foreign))} already have prices from another source. The demo "
            "uses DEMO-* symbols for invented securities only; rename or remove those first."
        )
    taken = session.scalar(
        select(Portfolio.id).where(Portfolio.name == DEMO_NAME, Portfolio.is_demo.is_(False))
    )
    if taken is not None:
        raise DemoError(f"A portfolio that is not a demo is already named {DEMO_NAME!r}.")


def status(factory: sessionmaker[Session]) -> DemoStatus:
    with factory() as session:
        source_id = _source_id(session)
        count, first, last = session.execute(
            select(
                func.count(), func.min(MarketPrice.price_date), func.max(MarketPrice.price_date)
            ).where(MarketPrice.data_source_id == source_id)
        ).one()
        securities = session.scalars(
            select(Security.symbol)
            .join(MarketPrice, MarketPrice.security_id == Security.id)
            .where(MarketPrice.data_source_id == source_id)
            .distinct()
            .order_by(Security.symbol)
        ).all()
        portfolios = session.execute(
            select(Portfolio.id, Portfolio.name).where(Portfolio.is_demo.is_(True))
        ).all()
        companies = session.scalar(select(func.count()).select_from(Company)) or 0
    return DemoStatus(
        demo_prices=count,
        first_date=first,
        last_date=last,
        securities=list(securities),
        portfolios=[{"id": pid, "name": name} for pid, name in portfolios],
        companies=companies,
    )


def remove(factory: sessionmaker[Session]) -> DemoStatus:
    """Delete demo portfolios, demo prices and the DEMO-* securities left unused. Returns what
    was there before."""
    before = status(factory)
    with factory.begin() as session:
        source_id = _source_id(session)
        session.execute(delete(Portfolio).where(Portfolio.is_demo.is_(True)))
        session.execute(delete(MarketPrice).where(MarketPrice.data_source_id == source_id))
        priced = select(MarketPrice.security_id).distinct()
        traded = select(PortfolioTransaction.security_id).where(
            PortfolioTransaction.security_id.is_not(None)
        )
        benchmarks = select(Portfolio.benchmark_security_id).where(
            Portfolio.benchmark_security_id.is_not(None)
        )
        session.execute(
            delete(Security).where(
                Security.symbol.like(f"{SYMBOL_PREFIX}%"),
                Security.id.not_in(priced),
                Security.id.not_in(traded),
                Security.id.not_in(benchmarks),
            )
        )
    return before


def _quantity(budget: str, price: Decimal) -> Decimal:
    return (Decimal(budget) / price).quantize(WHOLE, rounding=ROUND_DOWN)


def seed(factory: sessionmaker[Session], *, end: date, replace: bool = False) -> DemoStatus:
    """Generate the demo prices through the price pipeline and build the demo portfolio."""
    with factory() as session:
        _check_collisions(session)
        existing = session.scalar(select(func.count()).where(Portfolio.is_demo.is_(True)))
    if existing and not replace:
        raise DemoError("A demo portfolio already exists. Use --replace to rebuild it.")
    if existing:
        remove(factory)

    provider = DemoPriceProvider(end)
    pipeline = PricePipeline(factory)
    for security in SECURITIES:
        summary = pipeline.import_prices(
            provider,
            security.symbol,
            run_type="price_import",
            parameters={"demo": True, "generator_end": end.isoformat()},
            security_type=security.security_type,
        )
        if summary.status != "succeeded":
            raise DemoError(
                f"Storing demo prices for {security.symbol} did not succeed "
                f"({summary.status}): {summary.error_summary or 'see the run record'}."
            )

    days = provider.dates()

    def price(symbol: str, index: int) -> Decimal:
        return provider.close_on(symbol, days[index]).quantize(CENTS)

    def on(index: int) -> date:
        return days[index]

    with factory() as session:
        created = portfolio_service.create_portfolio(
            session,
            PortfolioIn(
                name=DEMO_NAME,
                description=DEMO_DESCRIPTION,
                cost_basis_method="fifo",
                benchmark_symbol=BENCHMARK,
            ),
        )
        pid = created.id
        growth = _quantity("25000", price("DEMO-GROWTH", 1))
        value = _quantity("25000", price("DEMO-VALUE", 1))
        entries: list[dict[str, object]] = [
            {"txn_type": "deposit", "trade_date": on(0), "amount": Decimal("100000")},
            {"symbol": "DEMO-GROWTH", "quantity": growth, "day": 1},
            {"symbol": "DEMO-VALUE", "quantity": value, "day": 1},
            {
                "symbol": "DEMO-BOND",
                "quantity": _quantity("30000", price("DEMO-BOND", 1)),
                "day": 1,
            },
            {"symbol": BENCHMARK, "quantity": _quantity("15000", price(BENCHMARK, 1)), "day": 1},
            {"txn_type": "deposit", "trade_date": on(252), "amount": Decimal("10000")},
            {"symbol": BENCHMARK, "quantity": _quantity("9000", price(BENCHMARK, 253)), "day": 253},
            {
                "txn_type": "dividend",
                "trade_date": on(380),
                "symbol": "DEMO-VALUE",
                "amount": (value * Decimal("0.50")).quantize(CENTS),
            },
            {
                "txn_type": "sell",
                "symbol": "DEMO-GROWTH",
                "quantity": (growth / 2).quantize(WHOLE, rounding=ROUND_DOWN),
                "day": 500,
            },
        ]
        for entry in entries:
            if "day" in entry:
                index = int(str(entry.pop("day")))
                symbol = str(entry["symbol"])
                entry = {
                    "txn_type": entry.get("txn_type", "buy"),
                    "trade_date": on(index),
                    "symbol": symbol,
                    "quantity": entry["quantity"],
                    "price": price(symbol, index),
                    "fees": Decimal("1"),
                }
            portfolio_service.add_transaction(
                session, pid, TransactionIn.model_validate({**entry, "note": "Demo (synthetic)"})
            )
        session.execute(update(Portfolio).where(Portfolio.id == pid).values(is_demo=True))
        session.commit()
    return status(factory)
