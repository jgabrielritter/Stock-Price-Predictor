"""FastAPI dependencies."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import DatabaseNotConfiguredError, LocalOnlyFeatureError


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
