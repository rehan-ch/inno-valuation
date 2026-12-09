"""Security headers on every API response (P8.02).

The API answers with JSON, a CSV export and PDF files, never with a page, so the headers
say exactly that:

- ``X-Content-Type-Options: nosniff``: a response is what its content type says.
- ``Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`` and
  ``X-Frame-Options: DENY``: nothing in a response may load or run anything, and no page
  may frame it.
- ``Referrer-Policy: no-referrer``: an address of ours (it can hold a record's id) is
  never passed on to another site.
- ``Cache-Control: no-store``, unless the route set its own: answers hold client data and
  belong in no cache.
- ``Strict-Transport-Security`` on deployed sites only: there the API is served over
  HTTPS and a browser must never fall back to plain HTTP. Locally it is plain HTTP.

The interactive docs (development and test only) are pages that load their own scripts,
so the content policy is left off those paths.

Added last in ``create_app`` so it is the outermost layer: the headers are on every
response, including CORS preflights and the refusals of the layers inside it.
"""

from typing import Final

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

CONTENT_SECURITY_POLICY: Final = "default-src 'none'; frame-ancestors 'none'"
# One year, as browsers' own guidance asks. No "preload": that is a separate, hard to
# reverse decision about the whole domain.
STRICT_TRANSPORT_SECURITY: Final = "max-age=31536000; includeSubDomains"

ALWAYS: Final[dict[str, str]] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}


class SecurityHeadersMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        *,
        https_only: bool,
        docs_paths: frozenset[str] = frozenset(),
    ) -> None:
        self.app = app
        self.https_only = https_only
        self.docs_paths = docs_paths

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        is_docs = scope["path"] in self.docs_paths

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in ALWAYS.items():
                    headers[name] = value
                if not is_docs:
                    headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
                if "Cache-Control" not in headers:
                    headers["Cache-Control"] = "no-store"
                if self.https_only:
                    headers["Strict-Transport-Security"] = STRICT_TRANSPORT_SECURITY
            await send(message)

        await self.app(scope, receive, send_with_headers)
