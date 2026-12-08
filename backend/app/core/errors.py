"""Single error envelope and the exception handlers that produce it.

Every error response has the shape ``{"error": {"code": "...", "message": "..."}}``.
Validation errors add ``error.details``.
"""

import logging
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.log_privacy import carries_data, log_exception
from app.scoring.errors import ScoringError

logger = logging.getLogger(__name__)

HTTP_STATUS_CODES: dict[int, str] = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: "validation_error",
    429: "too_many_requests",
}


class AppError(Exception):
    """Domain error raised by services and dependencies."""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def error_body(code: str, message: str, details: Any | None = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        error["details"] = details
    return {"error": error}


SERVER_ERROR_MIN = 500  # first HTTP 5xx status


def _code_for_status(status_code: int) -> str:
    if status_code in HTTP_STATUS_CODES:
        return HTTP_STATUS_CODES[status_code]
    return "internal_error" if status_code >= SERVER_ERROR_MIN else "http_error"


async def app_error_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, AppError):  # not assert: asserts vanish under python -O
        raise TypeError(type(exc).__name__)
    return JSONResponse(status_code=exc.status_code, content=error_body(exc.code, exc.message))


async def http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, StarletteHTTPException):  # not assert: asserts vanish under python -O
        raise TypeError(type(exc).__name__)
    if isinstance(exc.detail, str):
        message = exc.detail
    else:
        try:
            message = HTTPStatus(exc.status_code).phrase
        except ValueError:
            message = "Error"
    return JSONResponse(
        status_code=exc.status_code,
        content=error_body(_code_for_status(exc.status_code), message),
        headers=exc.headers,
    )


async def validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):  # not assert: asserts vanish under python -O
        raise TypeError(type(exc).__name__)
    # Drop the submitted input from details so user text never echoes into responses or logs.
    details = [
        {key: value for key, value in err.items() if key not in ("input", "ctx", "url")}
        for err in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content=error_body(
            "validation_error", "The request is not valid.", jsonable_encoder(details)
        ),
    )


async def scoring_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Bad input that reached the scoring engine is the caller's fault, never a 500.

    Services should validate first; this is the backstop. The engine's message may quote
    caller values, so it is neither returned nor logged.
    """
    if not isinstance(exc, ScoringError):  # not assert: asserts vanish under python -O
        raise TypeError(type(exc).__name__)
    logger.warning("Scoring rejected input on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=422,
        content=error_body("invalid_input", "The input could not be scored. Check the values."),
    )


class ResponseBrokenError(RuntimeError):
    """Stands in for an error raised after a response began, whose own message would
    quote client data. Its text is the original error's type."""


class UnhandledErrorMiddleware:
    """Turn any unhandled exception into the 500 envelope.

    A pure ASGI middleware instead of an ``Exception`` handler: Starlette runs that handler in
    ServerErrorMiddleware, outside CORSMiddleware, so 500s would lose their CORS headers.
    Add this before CORSMiddleware so CORS wraps it.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as error:
            if response_started:
                # Too late to send an envelope; let the server close the connection. The
                # server logs what it is handed, message included, so an error that
                # quotes data is logged here without it and a plain one is handed on.
                if not carries_data(error):
                    raise
                log_exception(
                    logger,
                    "Error after the response began on %s %s",
                    scope["method"],
                    scope["path"],
                )
                raise ResponseBrokenError(type(error).__name__) from None
            # Not logger.exception: a database or validation error quotes the data it
            # failed on, and that data must not reach the logs.
            log_exception(logger, "Unhandled error on %s %s", scope["method"], scope["path"])
            response = JSONResponse(
                status_code=500,
                content=error_body("internal_error", "Something went wrong."),
            )
            await response(scope, receive, send)


def register_exception_handlers(app: FastAPI) -> None:
    """The one place where error handlers are attached to the app.

    Unhandled exceptions are caught by ``UnhandledErrorMiddleware``, added in ``create_app``.
    """
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(ScoringError, scoring_error_handler)
