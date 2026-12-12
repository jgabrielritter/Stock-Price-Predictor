"""ORM models. Import every model here so Alembic autogenerate sees the full metadata."""

from app.models.data_source import DataSource
from app.models.ingestion import IngestionRun, ValidationResult
from app.models.sec import (
    Company,
    CompanyIdentifier,
    NormalizedFact,
    NormalizedFactSource,
    SecFiling,
    SecRawFact,
    SecSourceDocument,
    SecTickerMapEntry,
    XbrlConcept,
)

__all__ = [
    "Company",
    "CompanyIdentifier",
    "DataSource",
    "IngestionRun",
    "NormalizedFact",
    "NormalizedFactSource",
    "SecFiling",
    "SecRawFact",
    "SecSourceDocument",
    "SecTickerMapEntry",
    "ValidationResult",
    "XbrlConcept",
]
