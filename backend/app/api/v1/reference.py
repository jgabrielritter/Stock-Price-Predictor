from fastapi import APIRouter

from app.schemas.companies import MappingRegistry
from app.services.companies import mapping_registry

router = APIRouter(prefix="/reference", tags=["reference"])


@router.get(
    "/sec-mappings",
    response_model=MappingRegistry,
    summary="Standardized metrics and the SEC XBRL concepts mapped (or excluded) for each",
)
def get_sec_mappings() -> MappingRegistry:
    return mapping_registry()
