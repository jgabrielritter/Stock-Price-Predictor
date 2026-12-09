from fastapi import APIRouter

from app.api.v1 import data_sources, health, metrics, pipeline

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(metrics.router)
api_router.include_router(data_sources.router)
api_router.include_router(pipeline.router)
