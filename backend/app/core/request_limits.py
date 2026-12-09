"""A ceiling on the size of a request body (P8.01).

Every body the API accepts is JSON made of fields with their own length limits; the
largest honest request (a team's 60 agreed answers with a note on each) stays far below
``MAX_BODY_BYTES``. Without a ceiling the server would read and parse whatever arrives
before any of those field limits is looked at.

Two checks, because a client need not say how much it will send:

- a ``Content-Length`` above the ceiling is refused before a byte of the body is read;
- a body that arrives in chunks is counted as it is read, and refused once it passes the
  ceiling.

Both answer 413 in the usual error envelope. Add this middleware before CORSMiddleware so
that CORS wraps it and the browser can read the refusal.
"""

from typing import Final

from fastapi import HTTPException, status
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import error_body

MAX_BODY_BYTES: Final = 1024 * 1024
TOO_LARGE_MESSAGE: Final = "The request is too large."


class BodySizeLimitMiddleware:
    """Refuse a request whose body is larger than ``max_bytes``. Pure ASGI: it reads no
    body itself, it only counts what the application reads."""

    def __init__(self, app: ASGIApp, max_bytes: int = MAX_BODY_BYTES) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        declared = _content_length(scope)
        if declared is not None and declared > self.max_bytes:
            response = JSONResponse(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                content=error_body("payload_too_large", TOO_LARGE_MESSAGE),
                # The body is not read, so the connection cannot be used again.
                headers={"Connection": "close"},
            )
            await response(scope, receive, send)
            return

        received = 0

        async def counting_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    # Raised into the route's body read; FastAPI passes an HTTPException
                    # from there on to the handler that writes the error envelope.
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE, detail=TOO_LARGE_MESSAGE
                    )
            return message

        await self.app(scope, counting_receive, send)


def _content_length(scope: Scope) -> int | None:
    """The declared body size, or None when it is absent or not a plain number (the server
    refuses a malformed one itself)."""
    for name, value in scope["headers"]:
        if name == b"content-length":
            text = value.decode("latin-1").strip()
            return int(text) if text.isascii() and text.isdigit() else None
    return None
