"""FastAPI dependencies."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Path, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import DatabaseNotConfiguredError, LocalOnlyFeatureError
from app.models.portfolio import Portfolio


def get_app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_db_session(request: Request) -> Iterator[Session]:
    factory = request.app.state.session_factory
    if factory is None:
        raise DatabaseNotConfiguredError("DATABASE_URL is not set.")
    session: Session = factory()
    try:
        yield session
    finally:
        session.close()


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
SessionDep = Annotated[Session, Depends(get_db_session)]


def require_local_features(request: Request) -> None:
    """Portfolio and raw-price endpoints have no authentication yet: refuse them unless the
    API runs in a development or test environment."""
    settings: Settings = request.app.state.settings
    if not settings.local_features_enabled:
        raise LocalOnlyFeatureError(
            "Portfolios and stored prices are served only when FINSIGHT_ENV is development or "
            "test, because FinSight has no login yet. This instance runs with "
            f"FINSIGHT_ENV={settings.finsight_env}."
        )


def is_demo_portfolio(session: Session, portfolio_id: int) -> bool:
    return bool(session.scalar(select(Portfolio.is_demo).where(Portfolio.id == portfolio_id)))


def require_local_or_demo_portfolio(
    request: Request,
    session: SessionDep,
    portfolio_id: Annotated[int, Path(ge=1)],
) -> None:
    """Read access to one portfolio. A shared deployment serves demo portfolios (``is_demo``)
    read-only, so visitors can see the app work on SYNTHETIC data; every other portfolio stays
    local only. An unknown id gets the same 403 as a private one, so ids cannot be probed."""
    settings: Settings = request.app.state.settings
    if settings.local_features_enabled or is_demo_portfolio(session, portfolio_id):
        return
    raise LocalOnlyFeatureError(
        "Only demo portfolios are served when FINSIGHT_ENV is not development or test, "
        "because FinSight has no login yet. This instance runs with "
        f"FINSIGHT_ENV={settings.finsight_env}."
    )
