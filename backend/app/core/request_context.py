"""Per-request context (request ID) shared by logging and error handlers."""

from contextvars import ContextVar

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
