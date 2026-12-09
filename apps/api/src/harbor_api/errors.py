"""Errors as RFC 9457 `application/problem+json`, with the request's correlation id."""

from __future__ import annotations

import structlog
from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from harbor_common.log import get_logger

log = get_logger(__name__)
PROBLEM_JSON = "application/problem+json"
_TITLES = {
    400: "Bad request", 401: "Not authenticated", 403: "Forbidden", 404: "Not found",
    405: "Method not allowed", 409: "Conflict", 422: "Validation error",
    429: "Too many requests", 500: "Internal server error",
}  # fmt: skip


def problem(
    status: int, title: str | None = None, detail: str | None = None, **headers: str
) -> HTTPException:
    """Build the exception a route raises; the handler below renders it as problem+json."""
    return HTTPException(
        status_code=status,
        detail={"title": title or _TITLES.get(status, "Error"), "detail": detail},
        headers={k.replace("_", "-"): v for k, v in headers.items()} or None,
    )


def _response(
    request: Request,
    status: int,
    title: str,
    detail: object,
    headers: dict[str, str] | None = None,
    **extra: object,
) -> JSONResponse:
    body = {
        "type": "about:blank",
        "title": title,
        "status": status,
        "detail": detail,
        "instance": request.url.path,
        "correlation_id": structlog.contextvars.get_contextvars().get("correlation_id"),
        **extra,
    }
    return JSONResponse(
        jsonable_encoder(body), status_code=status, media_type=PROBLEM_JSON, headers=headers
    )


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        if isinstance(exc.detail, dict) and "title" in exc.detail:
            title, detail = exc.detail["title"], exc.detail.get("detail")
        else:
            title, detail = _TITLES.get(exc.status_code, "Error"), exc.detail
        return _response(request, exc.status_code, title, detail, dict(exc.headers or {}))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"field": ".".join(str(p) for p in e["loc"]), "message": e["msg"]} for e in exc.errors()
        ]
        return _response(
            request, 422, "Validation error", "The request is not valid.", errors=errors
        )

    @app.exception_handler(Exception)
    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        # The detail stays in the log: never leak internals to the client.
        log.error("unhandled_error", path=request.url.path, error=repr(exc), exc_info=exc)
        return _response(request, 500, "Internal server error", "Something went wrong.")
