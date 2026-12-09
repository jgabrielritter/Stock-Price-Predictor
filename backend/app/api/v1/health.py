from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.api.deps import SettingsDep
from app.schemas.health import ApiHealth, DatabaseHealth
from app.services.health import api_health, database_health

router = APIRouter(prefix="/health", tags=["health"])


@router.get("", response_model=ApiHealth, summary="API liveness and configuration status")
def get_health(settings: SettingsDep) -> ApiHealth:
    return api_health(settings)


@router.get(
    "/database",
    response_model=DatabaseHealth,
    summary="Database connectivity and migration status",
    responses={503: {"model": DatabaseHealth, "description": "Database not healthy"}},
)
def get_database_health(request: Request) -> JSONResponse:
    result = database_health(request.app.state.engine)
    return JSONResponse(
        result.model_dump(mode="json"), status_code=200 if result.status == "healthy" else 503
    )
