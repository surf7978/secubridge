"""Shared HTTP error responses for the public FastAPI application."""
from __future__ import annotations

import logging
import re

from fastapi import FastAPI, HTTPException as FastAPIHTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.contracts import ErrorResponse
from backend.request_id import REQUEST_ID_HEADER, request_id_of

logger = logging.getLogger(__name__)

API_ERROR_RESPONSES = {
    status_code: {"model": ErrorResponse, "description": description}
    for status_code, description in (
        (400, "The request is invalid."),
        (401, "Authentication is required or invalid."),
        (403, "The caller is not allowed to perform this operation."),
        (404, "The requested resource was not found."),
        (405, "The HTTP method is not allowed."),
        (409, "The request conflicts with the current resource state."),
        (413, "The request is too large."),
        (415, "The request media type is not supported."),
        (422, "The request fields are invalid."),
        (429, "The request limit was reached."),
        (500, "The server could not complete the request."),
        (502, "An upstream operation failed."),
        (503, "A required service is unavailable."),
    )
}

_SAFE_ERROR_CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_STATUS_CODES = {
    400: "INVALID_REQUEST",
    401: "AUTHENTICATION_REQUIRED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    413: "REQUEST_TOO_LARGE",
    415: "UNSUPPORTED_MEDIA_TYPE",
    422: "INVALID_REQUEST",
    429: "RATE_LIMITED",
    500: "INTERNAL_SERVER_ERROR",
    502: "BAD_GATEWAY",
    503: "SERVICE_UNAVAILABLE",
}


def install_api_error_handlers(app: FastAPI) -> None:
    """Install the common top-level ``{code: ...}`` response contract."""

    @app.exception_handler(StarletteHTTPException)
    @app.exception_handler(FastAPIHTTPException)
    async def http_error(_request, exc: StarletteHTTPException):
        detail = exc.detail
        code = detail.get("code") if isinstance(detail, dict) else None
        if not isinstance(code, str) or not _SAFE_ERROR_CODE.fullmatch(code):
            code = _STATUS_CODES.get(exc.status_code, "HTTP_ERROR")
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": code},
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request, _exc: RequestValidationError):
        return JSONResponse(status_code=422, content={"code": "INVALID_REQUEST"})

    @app.exception_handler(Exception)
    async def internal_error(request, exc: Exception):
        # Exception text can contain request data; keep this application log generic.
        request_id = request_id_of(request)
        logger.error(
            "unhandled_api_error type=%s request_id=%s",
            type(exc).__name__,
            request_id or "-",
        )
        # 500 처리기는 사용자 미들웨어 바깥에서 돌므로 요청 ID 헤더를 여기서 붙인다.
        return JSONResponse(
            status_code=500,
            content={"code": "INTERNAL_SERVER_ERROR"},
            headers={REQUEST_ID_HEADER: request_id} if request_id else None,
        )
