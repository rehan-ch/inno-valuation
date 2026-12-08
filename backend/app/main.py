import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.errors import UnhandledErrorMiddleware, register_exception_handlers
from app.core.request_limits import BodySizeLimitMiddleware
from app.core.security_headers import SecurityHeadersMiddleware
from app.core.sessions import CSRF_HEADER
from app.core.settings import get_settings

logger = logging.getLogger(__name__)

# Interactive docs and the schema are served only where developers work. Deployed APIs do
# not advertise their routes.
DOCS_ENVIRONMENTS = frozenset({"development", "test"})
DOCS_PATH = "/docs"
REDOC_PATH = "/redoc"

# Only what the frontend sends. A test fails if a route uses a method missing here.
CORS_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
CORS_HEADERS = ("Content-Type", CSRF_HEADER)


def create_app() -> FastAPI:
    settings = get_settings()
    if settings.is_deployed and not settings.resend_api_key:
        # Account emails will fail (loudly, in the task) until the key is set.
        logger.error("RESEND_API_KEY is not set: verification and reset emails cannot be sent.")
    docs_on = settings.environment in DOCS_ENVIRONMENTS
    app = FastAPI(
        title="InnoValuation API",
        version=settings.app_version,
        docs_url=DOCS_PATH if docs_on else None,
        redoc_url=REDOC_PATH if docs_on else None,
        openapi_url="/openapi.json" if docs_on else None,
    )
    # Middleware is added from the inside out: the last one added sees a request first.
    # Added first so it sits inside CORSMiddleware and 500 responses keep CORS headers.
    app.add_middleware(UnhandledErrorMiddleware)
    # Inside CORSMiddleware too, so the browser can read a "too large" refusal.
    app.add_middleware(BodySizeLimitMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.frontend_origin],
        allow_credentials=True,
        allow_methods=list(CORS_METHODS),
        allow_headers=list(CORS_HEADERS),
    )
    # Outermost: its headers are on every response, CORS preflights included.
    app.add_middleware(
        SecurityHeadersMiddleware,
        https_only=settings.is_deployed,
        docs_paths=frozenset({DOCS_PATH, REDOC_PATH}) if docs_on else frozenset(),
    )
    register_exception_handlers(app)
    app.include_router(api_router, prefix="/api/v1")
    return app


app = create_app()
