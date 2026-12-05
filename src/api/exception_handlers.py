"""Global FastAPI exception handlers mapping errors to structured JSON envelopes."""

import logging
import math
from decimal import Decimal
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.core.exceptions import DomainError
from src.core.logging import correlation_id_var

logger = logging.getLogger(__name__)


def _sanitize_for_json(value: Any) -> Any:
    """Recursively replace non-finite floats (NaN/Inf) so JSON serialization never crashes."""
    if isinstance(value, float):
        return None if not math.isfinite(value) else value
    if isinstance(value, dict):
        return {str(k): _sanitize_for_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_for_json(v) for v in value]
    if isinstance(value, tuple):
        return [_sanitize_for_json(v) for v in value]
    return value


def _error_response(
    status_code: int,
    code: str,
    message: str,
    details: object = None,
) -> JSONResponse:
    safe_details = _sanitize_for_json(details if details is not None else {})
    payload = jsonable_encoder(
        {
            "error": {
                "code": code,
                "message": message,
                "details": safe_details,
                "correlation_id": correlation_id_var.get(),
            }
        },
        custom_encoder={Decimal: str},
    )
    return JSONResponse(status_code=status_code, content=payload)


def register_exception_handlers(app: FastAPI) -> None:
    """Attach deterministic domain, validation, HTTP, and fallback error handlers."""

    @app.exception_handler(DomainError)
    async def domain_error_handler(_request: Request, exc: DomainError) -> JSONResponse:
        return _error_response(exc.http_status, exc.code, exc.message, exc.details)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return _error_response(
            422,
            "REQUEST_VALIDATION_ERROR",
            "Request validation failed",
            {"errors": exc.errors()},
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error_handler(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _error_response(
            exc.status_code,
            f"HTTP_{exc.status_code}",
            str(exc.detail),
            {},
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled application error: %s", type(exc).__name__)
        return _error_response(
            500,
            "INTERNAL_SERVER_ERROR",
            "An unexpected internal error occurred",
            {},
        )
