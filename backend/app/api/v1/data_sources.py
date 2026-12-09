from fastapi import APIRouter

from app.api.deps import SessionDep, SettingsDep
from app.schemas.common import PROBLEM_RESPONSES
from app.schemas.data_sources import DataSourceList
from app.services.data_sources import list_data_sources

router = APIRouter(prefix="/data-sources", tags=["data sources"])


@router.get(
    "",
    response_model=DataSourceList,
    responses=PROBLEM_RESPONSES,
    summary="Registered data sources with configuration and ingestion status",
)
def get_data_sources(session: SessionDep, settings: SettingsDep) -> DataSourceList:
    return DataSourceList(items=list_data_sources(session, settings))
