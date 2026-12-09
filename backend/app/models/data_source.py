"""Registered external data sources (provenance backbone)."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, DateTime, SmallInteger, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.db.base import Base

# Keys that suggest a credential. Secrets belong in the environment, never in this table.
_SECRET_KEY_PATTERN = re.compile(
    r"(secret|password|passwd|token|api[_-]?key|credential|private[_-]?key)", re.I
)


def find_secret_like_keys(value: Any, path: str = "") -> list[str]:
    """Return dotted paths of keys in a JSON-like structure that look like credentials."""
    found: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            key_path = f"{path}.{key}" if path else str(key)
            if _SECRET_KEY_PATTERN.search(str(key)):
                found.append(key_path)
            found.extend(find_secret_like_keys(item, key_path))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found.extend(find_secret_like_keys(item, f"{path}[{index}]"))
    return found


class DataSource(Base):
    __tablename__ = "data_sources"
    __table_args__ = (
        CheckConstraint("code ~ '^[a-z0-9_]{2,64}$'", name="code_format"),
        CheckConstraint(
            "source_type IN ('regulatory_filings', 'market_prices', 'reference_rates')",
            name="source_type_allowed",
        ),
        CheckConstraint("jsonb_typeof(configuration) = 'object'", name="configuration_is_object"),
    )

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(Text, unique=True)
    provider: Mapped[str] = mapped_column(Text)
    source_name: Mapped[str] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="false")
    configuration: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    @validates("configuration")
    def _reject_secrets(self, _key: str, value: dict[str, Any]) -> dict[str, Any]:
        suspicious = find_secret_like_keys(value)
        if suspicious:
            raise ValueError(
                "data_sources.configuration must not contain credentials; "
                f"move these to environment variables: {', '.join(suspicious)}"
            )
        return value
