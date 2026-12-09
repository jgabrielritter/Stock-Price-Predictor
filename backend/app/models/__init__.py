"""ORM models. Import every model here so Alembic autogenerate sees the full metadata."""

from app.models.data_source import DataSource
from app.models.ingestion import IngestionRun, ValidationResult

__all__ = ["DataSource", "IngestionRun", "ValidationResult"]
