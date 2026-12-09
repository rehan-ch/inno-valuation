"""Session cookies: issue, refresh, read and clear.

Two cookies:
- ``iv_session``: the signed session JWT. httpOnly, so page scripts cannot read it.
- ``csrf_token``: readable by the frontend, which echoes it in the ``X-CSRF-Token``
  header on every unsafe request. The same value is inside the JWT, so a cookie planted
  by another site cannot pass the check (signed double submit).

Both are ``SameSite=Lax`` and ``Path=/``. In staging and production they are ``Secure``,
have no ``Domain``, and carry the ``__Host-`` prefix (``__Host-iv_session``,
``__Host-csrf_token``), so browsers refuse them from a sibling subdomain or plain http.
Locally the plain names are used, because browsers reject ``__Host-`` cookies over http.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Final

from fastapi import Request, Response

from app.core.security import (
    SessionClaims,
    constant_time_equal,
    decode_session,
    encode_session,
    new_csrf_token,
    new_session_id,
    sign_up_binding,
)
from app.core.settings import get_settings
from app.models import User

SESSION_COOKIE: Final = "iv_session"
# Left by a sign-up in its browser, for as long as its verification link lasts.
SIGN_UP_COOKIE: Final = "iv_sign_up"
SIGN_UP_COOKIE_LIFETIME: Final = timedelta(hours=24)
CSRF_COOKIE: Final = "csrf_token"
CSRF_HEADER: Final = "X-CSRF-Token"
HOST_PREFIX: Final = "__Host-"


def session_cookie_name() -> str:
    return _cookie_name(SESSION_COOKIE)


def csrf_cookie_name() -> str:
    return _cookie_name(CSRF_COOKIE)


def _cookie_name(base: str) -> str:
    return f"{HOST_PREFIX}{base}" if get_settings().is_deployed else base


def session_lifetime() -> timedelta:
    return timedelta(days=get_settings().session_lifetime_days)


def start_session(
    response: Response, user: User, *, active_org_id: uuid.UUID | None
) -> SessionClaims:
    """A new session with its own id, a fresh CSRF token and the full lifetime."""
    claims = SessionClaims(
        user_id=user.id,
        session_version=user.session_version,
        csrf=new_csrf_token(),
        active_org_id=active_org_id,
        expires_at=datetime.now(UTC) + session_lifetime(),
        sid=new_session_id(),
    )
    _set_cookies(response, claims)
    return claims


def refresh_session(
    response: Response, claims: SessionClaims, *, active_org_id: uuid.UUID | None
) -> SessionClaims:
    """Re-issue the same session with a new active organisation.

    Keeps the session id, the CSRF token (requests already in flight stay valid) and the
    original end time (switching organisation never extends a session).
    """
    updated = SessionClaims(
        user_id=claims.user_id,
        session_version=claims.session_version,
        csrf=claims.csrf,
        active_org_id=active_org_id,
        expires_at=claims.expires_at,
        sid=claims.sid,
    )
    _set_cookies(response, updated)
    return updated


def read_session(request: Request) -> SessionClaims | None:
    token = request.cookies.get(session_cookie_name())
    return decode_session(token) if token else None


def clear_session(response: Response) -> None:
    secure = get_settings().is_deployed
    response.delete_cookie(
        session_cookie_name(), path="/", secure=secure, httponly=True, samesite="lax"
    )
    response.delete_cookie(
        csrf_cookie_name(), path="/", secure=secure, httponly=False, samesite="lax"
    )


def _set_cookies(response: Response, claims: SessionClaims) -> None:
    secure = get_settings().is_deployed
    max_age = max(0, round((claims.expires_at - datetime.now(UTC)).total_seconds()))
    response.set_cookie(
        session_cookie_name(),
        encode_session(claims),
        max_age=max_age,
        path="/",
        secure=secure,
        httponly=True,
        samesite="lax",
    )
    response.set_cookie(
        csrf_cookie_name(),
        claims.csrf,
        max_age=max_age,
        path="/",
        secure=secure,
        httponly=False,
        samesite="lax",
    )


def sign_up_cookie_name() -> str:
    return _cookie_name(SIGN_UP_COOKIE)


def set_sign_up_cookie(response: Response, normalised_email: str) -> None:
    """Mark this browser as the one that signed up with ``normalised_email``. Set on every
    sign-up answer, whether or not the email had an account, so it reveals nothing."""
    response.set_cookie(
        sign_up_cookie_name(),
        sign_up_binding(normalised_email),
        max_age=round(SIGN_UP_COOKIE_LIFETIME.total_seconds()),
        path="/",
        secure=get_settings().is_deployed,
        httponly=True,
        samesite="lax",
    )


def signed_up_here(request: Request, normalised_email: str) -> bool:
    """Whether this browser signed up with ``normalised_email``."""
    value = request.cookies.get(sign_up_cookie_name())
    return value is not None and constant_time_equal(value, sign_up_binding(normalised_email))
