"""One error shape for the whole service: a code, a message and, for input errors, the fields."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException as StarletteHTTPException

from callboard.log import correlation_id, event

logger = logging.getLogger("callboard.web")


class ErrorBody(BaseModel):
    code: str
    message: str
    fields: dict[str, str] | None = None
    request_id: str | None = None


class ApiError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        fields: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.fields = fields
        self.headers = headers


def bad_request(message: str, fields: dict[str, str] | None = None) -> ApiError:
    return ApiError(400, "bad_request", message, fields)


def unauthorized(message: str = "Sign in to continue.") -> ApiError:
    return ApiError(401, "unauthorized", message)


def forbidden(message: str = "Your role does not allow this.") -> ApiError:
    return ApiError(403, "forbidden", message)


def not_found(message: str = "Nothing here, or nothing you can open.") -> ApiError:
    return ApiError(404, "not_found", message)


def conflict(message: str) -> ApiError:
    return ApiError(409, "conflict", message)


def invalid(fields: dict[str, str]) -> ApiError:
    """Input that is well formed and still wrong. Each field says what to change."""
    return ApiError(422, "invalid_input", "Some fields need another look.", fields)


def too_many(message: str, retry_after: int) -> ApiError:
    return ApiError(429, "too_many_requests", message, headers={"Retry-After": str(retry_after)})


_DEFAULT_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "too_large",
    415: "unsupported_media_type",
    422: "invalid_input",
    429: "too_many_requests",
}


def _body(
    status: int, code: str, message: str, fields: dict[str, str] | None = None
) -> JSONResponse:
    body = ErrorBody(code=code, message=message, fields=fields, request_id=correlation_id.get())
    return JSONResponse(body.model_dump(exclude_none=True), status_code=status)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_request: Request, exc: ApiError) -> JSONResponse:
        response = _body(exc.status, exc.code, exc.message, exc.fields)
        for key, value in (exc.headers or {}).items():
            response.headers[key] = value
        return response

    @app.exception_handler(RequestValidationError)
    async def _invalid(_request: Request, exc: RequestValidationError) -> JSONResponse:
        fields: dict[str, str] = {}
        for problem in exc.errors():
            where = ".".join(str(part) for part in problem["loc"] if part not in ("body", "query"))
            fields[where or "request"] = str(problem["msg"])
        return _body(422, "invalid_input", "Some fields need another look.", fields)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _DEFAULT_CODES.get(exc.status_code, "error")
        message = str(exc.detail) if exc.status_code != 404 else not_found().message
        return _body(exc.status_code, code, message)

    @app.exception_handler(OperationalError)
    async def _database(request: Request, exc: OperationalError) -> JSONResponse:
        # No connection to be had, or the database went away mid request. Worth a retry.
        event(logger, "request.database_unavailable", logging.ERROR, path=request.url.path)
        response = _body(503, "unavailable", "The database did not answer. Try again in a moment.")
        response.headers["Retry-After"] = "5"
        return response

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        # The caller gets a request id to quote. The stack stays in the log.
        event(
            logger,
            "request.failed",
            logging.ERROR,
            path=request.url.path,
            error=type(exc).__name__,
            detail=str(exc)[:300],
        )
        return _body(500, "internal", "Something failed on our side. Quote the request id.")
