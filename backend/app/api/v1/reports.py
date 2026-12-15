from typing import Annotated

from fastapi import APIRouter, Depends, Path, Response

from app.api.deps import SessionDep, SettingsDep, require_local_features
from app.schemas.common import LOCAL_ONLY_RESPONSE, NOT_FOUND_RESPONSE, PROBLEM_RESPONSES
from app.schemas.reports import ReportCatalog, ReportCreate, ReportList, ReportOut
from app.services import reports as service

router = APIRouter(prefix="/reports", tags=["reports"])
RESPONSES = {**PROBLEM_RESPONSES, **LOCAL_ONLY_RESPONSE}
RESPONSES_WITH_404 = {**RESPONSES, **NOT_FOUND_RESPONSE}
ReportId = Annotated[int, Path(ge=1)]
FILE_RESPONSE: dict[int | str, dict[str, object]] = {
    200: {
        "description": "The stored file, exactly as generated",
        "content": {
            "text/csv": {},
            "application/pdf": {},
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {},
        },
    }
}


@router.get(
    "/types",
    response_model=ReportCatalog,
    responses=PROBLEM_RESPONSES,
    summary="Report types, formats, which are local only, and the export policy",
)
def report_types() -> ReportCatalog:
    return service.catalog()


@router.post(
    "",
    response_model=ReportOut,
    status_code=201,
    responses=RESPONSES_WITH_404,
    summary="Generate a report and store the file",
    description="Company and comparison reports are available wherever the API runs. Portfolio, "
    "risk and forecast reports are local only, like the data they contain.",
)
def create_report(body: ReportCreate, session: SessionDep, settings: SettingsDep) -> ReportOut:
    return service.create_report(session, settings, body)


@router.get(
    "",
    response_model=ReportList,
    responses=RESPONSES,
    dependencies=[Depends(require_local_features)],
    summary="Stored reports, newest first (local only)",
)
def list_reports(session: SessionDep) -> ReportList:
    return service.list_reports(session)


@router.get(
    "/{report_id}",
    response_model=ReportOut,
    responses=RESPONSES_WITH_404,
    summary="One stored report's details",
)
def get_report(report_id: ReportId, session: SessionDep, settings: SettingsDep) -> ReportOut:
    return service.get_report(session, settings, report_id)


@router.get(
    "/{report_id}/download",
    response_class=Response,
    responses={**FILE_RESPONSE, **RESPONSES_WITH_404},
    summary="Download the stored file; its SHA-256 is in the X-Content-SHA256 header",
)
def download(report_id: ReportId, session: SessionDep, settings: SettingsDep) -> Response:
    report = service.download(session, settings, report_id)
    return Response(
        content=report.content,
        media_type=report.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{report.file_name}"',
            "X-Content-SHA256": report.sha256,
            "ETag": f'"{report.sha256}"',
            "Cache-Control": "private, no-store" if report.local_only else "private, max-age=0",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete(
    "/{report_id}",
    status_code=204,
    response_class=Response,
    responses=RESPONSES_WITH_404,
    dependencies=[Depends(require_local_features)],
    summary="Delete a stored report (local only)",
)
def delete_report(report_id: ReportId, session: SessionDep) -> Response:
    service.delete_report(session, report_id)
    return Response(status_code=204)
