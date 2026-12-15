"""ORM models. Import every model here so Alembic autogenerate sees the full metadata."""

from app.models.data_source import DataSource
from app.models.forecast import ForecastEvaluation, ForecastPoint, ForecastRun
from app.models.ingestion import IngestionRun, ValidationResult
from app.models.market import CorporateAction, MarketPrice, Security
from app.models.portfolio import Portfolio, PortfolioTransaction
from app.models.reference_rate import ReferenceRateObservation
from app.models.report import GeneratedReport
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
    "CorporateAction",
    "DataSource",
    "ForecastEvaluation",
    "ForecastPoint",
    "ForecastRun",
    "GeneratedReport",
    "IngestionRun",
    "MarketPrice",
    "NormalizedFact",
    "NormalizedFactSource",
    "Portfolio",
    "PortfolioTransaction",
    "ReferenceRateObservation",
    "SecFiling",
    "SecRawFact",
    "SecSourceDocument",
    "SecTickerMapEntry",
    "Security",
    "ValidationResult",
    "XbrlConcept",
]
