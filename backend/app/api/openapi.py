"""OpenAPI document generation.

FastAPI documents every error response as `application/json`, and adds its own
`HTTPValidationError` schema for 422. FinSight's error handlers actually send RFC 9457
`application/problem+json` bodies (see app.core.errors), so the generated document is
corrected here. The TypeScript client types are generated from this document, so it must
describe what the API really returns.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

PROBLEM_MEDIA_TYPE = "application/problem+json"
PROBLEM_REF = "#/components/schemas/Problem"
_FASTAPI_VALIDATION_SCHEMAS = ("HTTPValidationError", "ValidationError")
_PROBLEM_SCHEMA_REFS = {
    PROBLEM_REF,
    *(f"#/components/schemas/{name}" for name in _FASTAPI_VALIDATION_SCHEMAS),
}


def _schema_ref(response: dict[str, Any]) -> str | None:
    schema = response.get("content", {}).get("application/json", {}).get("schema", {})
    ref = schema.get("$ref")
    return ref if isinstance(ref, str) else None


def _use_problem_media_type(document: dict[str, Any]) -> None:
    for operations in document.get("paths", {}).values():
        for operation in operations.values():
            for code, response in operation.get("responses", {}).items():
                if int(code) >= 400 and _schema_ref(response) in _PROBLEM_SCHEMA_REFS:
                    response["content"] = {PROBLEM_MEDIA_TYPE: {"schema": {"$ref": PROBLEM_REF}}}
    schemas = document.get("components", {}).get("schemas", {})
    for name in _FASTAPI_VALIDATION_SCHEMAS:
        schemas.pop(name, None)


def install_openapi(app: FastAPI) -> None:
    """Replace app.openapi with a generator that documents problem+json errors."""

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            document = get_openapi(
                title=app.title,
                version=app.version,
                openapi_version=app.openapi_version,
                description=app.description,
                routes=app.routes,
                license_info=app.license_info,
            )
            _use_problem_media_type(document)
            app.openapi_schema = document
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]
