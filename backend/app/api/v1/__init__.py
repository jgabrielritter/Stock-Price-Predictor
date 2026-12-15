from fastapi import APIRouter

from app.api.v1 import (
    companies,
    comparisons,
    data_sources,
    forecasting,
    health,
    market,
    metrics,
    pipeline,
    portfolios,
    reference,
    reports,
    risk,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(metrics.router)
api_router.include_router(companies.router)
api_router.include_router(comparisons.router)
api_router.include_router(data_sources.router)
api_router.include_router(pipeline.router)
api_router.include_router(reference.router)
api_router.include_router(market.router)
api_router.include_router(portfolios.router)
api_router.include_router(risk.router)
api_router.include_router(forecasting.router)
api_router.include_router(reports.router)
