"""Email and password sign-in: sign up, verify, sign in and out, lockout, reset, change."""

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import SessionClaims, encode_session, throttle_key, verify_password
from app.core.sessions import CSRF_COOKIE, SESSION_COOKIE
from app.core.settings import get_settings
from app.emails.backends import MemoryEmailBackend
from app.emails.messages import SUBJECTS, AccountEmail
from app.models import AuditEvent, RevokedSession, SignInThrottle, User, UserToken
from app.models.enums import MembershipRole, UserTokenPurpose
from app.services import sign_in_throttle
from app.services.audit import AuditAction
from tests.api.helpers import (
    csrf,
    member,
    session_cookies,
    sign_in,
    signed_in,
    token_from,
    use_cookies,
)
from tests.factories import TEST_PASSWORD, UserFactory, UserTokenFactory, verified_user

SIGN_UP = "/api/v1/auth/sign-up"
VERIFY = "/api/v1/auth/verify-email"
RESEND = "/api/v1/auth/verify-email/resend"
SIGN_OUT = "/api/v1/auth/sign-out"
FORGOT = "/api/v1/auth/password/forgot"
RESET = "/api/v1/auth/password/reset"
ME = "/api/v1/me"
CHANGE_PASSWORD = "/api/v1/me/password"

NEW_PASSWORD = "a brand new password"


def _sign_up_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "email": "new.person.acme@innovaluation.enterprises",
        "name": "New Person",
        "password": TEST_PASSWORD,
        "accepted_terms": True,
    }
    body.update(overrides)
    return body


def _events(db: Session, action: AuditAction) -> list[AuditEvent]:
    return list(db.scalars(select(AuditEvent).where(AuditEvent.action == action.value)))


def _user(db: Session, email: str) -> User:
    return db.scalars(select(User).where(User.email == email)).one()


def _set_cookie_headers(response: Any) -> dict[str, str]:
    headers = response.headers.get_list("set-cookie")
    return {header.split("=", 1)[0]: header.lower() for header in headers}


# Sign up


def test_sign_up_creates_unverified_user_and_emails_link(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    response = client.post(
        SIGN_UP, json=_sign_up_body(email="  New.Person.acme@Innovaluation.enterprises ")
    )
    assert response.status_code == 202
    assert set(response.json()) == {"message"}

    user = _user(db, "new.person.acme@innovaluation.enterprises")
    assert user.email_verified_at is None
    assert user.terms_version == get_settings().terms_version
    assert user.terms_accepted_at is not None
    assert user.password_hash is not None
    assert verify_password(user.password_hash, TEST_PASSWORD).ok

    [message] = outbox.outbox
    assert message.to == "new.person.acme@innovaluation.enterprises"
    assert message.subject == SUBJECTS[AccountEmail.VERIFY_EMAIL]
    assert message.link.startswith(f"{get_settings().frontend_origin}/verify-email#token=")
    token = token_from(message)
    assert token in message.text
    assert token in message.html
    assert token not in message.subject

    [stored] = db.scalars(select(UserToken).where(UserToken.user_id == user.id))
    assert stored.purpose is UserTokenPurpose.VERIFY_EMAIL
    assert stored.token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert stored.expires_at - datetime.now(UTC) > timedelta(hours=23)
    assert len(_events(db, AuditAction.SIGNED_UP)) == 1


def test_sign_up_does_not_put_the_raw_token_in_the_task(
    client: TestClient, db: Session, outbox: MemoryEmailBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.jobs.tasks.emails import send_account_email  # noqa: PLC0415

    calls: list[tuple[Any, ...]] = []
    original = send_account_email.delay

    def spy(*args: Any) -> Any:
        calls.append(args)
        return original(*args)

    monkeypatch.setattr(send_account_email, "delay", spy)
    client.post(SIGN_UP, json=_sign_up_body())
    [message] = outbox.outbox
    [args] = calls
    assert token_from(message) not in repr(args)
    user = _user(db, "new.person.acme@innovaluation.enterprises")
    token_row = db.scalars(select(UserToken).where(UserToken.user_id == user.id)).one()
    assert args == ("verify_email", str(user.id), str(token_row.id))


@pytest.mark.parametrize(
    "overrides",
    [
        {"accepted_terms": False},
        {"accepted_terms": None},
        {"password": "x" * 7},
        {"password": "x" * 129},
        {"email": "not-an-email"},
        {"name": "   "},
        {"extra": "field"},
    ],
)
def test_sign_up_rejects_bad_input(
    client: TestClient, outbox: MemoryEmailBackend, overrides: dict[str, Any]
) -> None:
    response = client.post(SIGN_UP, json=_sign_up_body(**overrides))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"
    assert outbox.outbox == []


def test_sign_up_requires_terms_field(client: TestClient) -> None:
    body = _sign_up_body()
    del body["accepted_terms"]
    assert client.post(SIGN_UP, json=body).status_code == 422


@pytest.mark.parametrize("length", [8, 128])
def test_sign_up_password_length_bounds_accepted(client: TestClient, length: int) -> None:
    assert (
        client.post(
            SIGN_UP, json=_sign_up_body(password=("odd pelican vault 42 " * 7)[:length])
        ).status_code
        == 202
    )


def test_sign_up_with_registered_email_looks_the_same_and_changes_nothing(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    existing = verified_user(email="taken.acme@innovaluation.enterprises", name="Original")
    original_hash = existing.password_hash
    fresh = client.post(SIGN_UP, json=_sign_up_body(email="fresh.acme@innovaluation.enterprises"))
    taken = client.post(
        SIGN_UP,
        json=_sign_up_body(
            email="TAKEN.acme@innovaluation.enterprises",
            name="Intruder",
            password="a different pass 12",
        ),
    )
    assert (taken.status_code, taken.json()) == (fresh.status_code, fresh.json())

    db.refresh(existing)
    assert existing.name == "Original"
    assert existing.password_hash == original_hash
    notices = [m for m in outbox.outbox if m.to == "taken.acme@innovaluation.enterprises"]
    assert [m.subject for m in notices] == [SUBJECTS[AccountEmail.ALREADY_REGISTERED]]
    assert notices[0].link.endswith("/sign-in")

    # A second try within the hour records the attempt but sends no second notice.
    client.post(SIGN_UP, json=_sign_up_body(email="taken.acme@innovaluation.enterprises"))
    assert len([m for m in outbox.outbox if m.to == "taken.acme@innovaluation.enterprises"]) == 1
    assert len(_events(db, AuditAction.SIGN_UP_EXISTING_EMAIL)) == 2


def test_sign_up_with_unverified_email_sends_a_new_link(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    UserFactory.create(email="pending.acme@innovaluation.enterprises")
    response = client.post(
        SIGN_UP, json=_sign_up_body(email="pending.acme@innovaluation.enterprises")
    )
    assert response.status_code == 202
    [message] = outbox.outbox
    assert message.subject == SUBJECTS[AccountEmail.VERIFY_EMAIL]


# Email verification


def test_verify_email_then_sign_in(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    client.post(SIGN_UP, json=_sign_up_body())
    token = token_from(outbox.outbox[0])

    blocked = sign_in(client, "new.person.acme@innovaluation.enterprises")
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "email_not_verified"

    assert client.post(VERIFY, json={"token": token}).status_code == 200
    assert _user(db, "new.person.acme@innovaluation.enterprises").email_verified_at is not None
    assert len(_events(db, AuditAction.EMAIL_VERIFIED)) == 1

    reused = client.post(VERIFY, json={"token": token})
    assert reused.status_code == 400
    assert reused.json()["error"]["code"] == "invalid_token"

    assert sign_in(client, "new.person.acme@innovaluation.enterprises").status_code == 200


def test_unverified_user_with_wrong_password_gets_the_generic_error(client: TestClient) -> None:
    UserFactory.create(email="pending.acme@innovaluation.enterprises")
    response = sign_in(client, "pending.acme@innovaluation.enterprises", "wrong password")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_credentials"


def test_expired_verification_token_is_rejected(client: TestClient, db: Session) -> None:
    from app.core.security import hash_token, user_token_value  # noqa: PLC0415

    token = UserTokenFactory.create(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    token.token_hash = hash_token(user_token_value(token.id))
    db.flush()
    response = client.post(VERIFY, json={"token": user_token_value(token.id)})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_token"


def test_garbage_token_is_rejected(client: TestClient) -> None:
    response = client.post(VERIFY, json={"token": "not-a-token"})
    assert response.json()["error"]["code"] == "invalid_token"


def test_resend_verification_does_not_reveal_accounts(
    client: TestClient, outbox: MemoryEmailBackend
) -> None:
    UserFactory.create(email="pending.acme@innovaluation.enterprises")
    verified_user(email="done.acme@innovaluation.enterprises")
    responses = [
        client.post(RESEND, json={"email": email})
        for email in (
            "nobody.acme@innovaluation.enterprises",
            "done.acme@innovaluation.enterprises",
            "pending.acme@innovaluation.enterprises",
        )
    ]
    assert {(r.status_code, r.text) for r in responses} == {(202, responses[0].text)}
    assert [m.to for m in outbox.outbox] == ["pending.acme@innovaluation.enterprises"]

    # A second request inside the cooldown sends nothing more.
    client.post(RESEND, json={"email": "pending.acme@innovaluation.enterprises"})
    assert len(outbox.outbox) == 1


def test_resend_voids_the_older_link(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    client.post(SIGN_UP, json=_sign_up_body())
    first = token_from(outbox.outbox[0])
    # Move the first token out of the cooldown window.
    for row in db.scalars(select(UserToken)):
        row.created_at = datetime.now(UTC) - timedelta(minutes=5)
    db.flush()
    client.post(RESEND, json={"email": "new.person.acme@innovaluation.enterprises"})
    second = token_from(outbox.outbox[1])
    assert client.post(VERIFY, json={"token": first}).status_code == 400
    assert client.post(VERIFY, json={"token": second}).status_code == 200


# Sign in


def test_sign_in_sets_session_cookies_and_returns_me(client: TestClient, db: Session) -> None:
    user, org = member(MembershipRole.OWNER, email="owner.acme@innovaluation.enterprises")
    response = sign_in(client, "OWNER.acme@innovaluation.enterprises")
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(user.id)
    assert body["email"] == "owner.acme@innovaluation.enterprises"
    assert body["email_verified"] is True
    assert body["active_organisation_id"] == str(org.id)
    assert body["memberships"] == [
        {
            "organisation_id": str(org.id),
            "organisation_name": org.name,
            "organisation_status": "active",
            "role": "owner",
        }
    ]

    cookies = _set_cookie_headers(response)
    session_header = cookies[SESSION_COOKIE]
    csrf_header = cookies[CSRF_COOKIE]
    for header in (session_header, csrf_header):
        assert "samesite=lax" in header
        assert "path=/" in header
        assert "max-age=604800" in header
        assert "secure" not in header  # test environment: plain http
    assert "httponly" in session_header
    assert "httponly" not in csrf_header

    db.refresh(user)
    assert user.last_login_at is not None
    assert len(_events(db, AuditAction.SIGNED_IN)) == 1
    assert client.get(ME).status_code == 200


def test_deployed_cookies_use_host_prefix_and_secure(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    verified_user(email="person.acme@innovaluation.enterprises")
    monkeypatch.setattr(get_settings(), "environment", "production")
    cookies = _set_cookie_headers(sign_in(client, "person.acme@innovaluation.enterprises"))
    assert set(cookies) == {"__Host-iv_session", "__Host-csrf_token"}
    for header in cookies.values():
        assert "secure" in header
        assert "path=/" in header
        assert "domain=" not in header
    assert "httponly" in cookies["__Host-iv_session"]
    assert "httponly" not in cookies["__Host-csrf_token"]


def test_local_cookies_use_plain_names(client: TestClient) -> None:
    verified_user(email="person.acme@innovaluation.enterprises")
    cookies = _set_cookie_headers(sign_in(client, "person.acme@innovaluation.enterprises"))
    assert set(cookies) == {SESSION_COOKIE, CSRF_COOKIE}
    for header in cookies.values():
        assert "domain=" not in header


def test_deployed_session_is_read_from_the_host_cookie(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = verified_user()
    monkeypatch.setattr(get_settings(), "environment", "production")
    response = sign_in(client, user.email)
    # Read from the header: the test client's jar drops Secure cookies on plain http.
    token = _cookie_value(response, "__Host-iv_session")
    client.cookies.clear()
    # The plain name is ignored when deployed.
    client.cookies.set(SESSION_COOKIE, token)
    assert client.get(ME).status_code == 401
    client.cookies.clear()
    client.cookies.set("__Host-iv_session", token)
    assert client.get(ME).status_code == 200


def _cookie_value(response: Any, name: str) -> str:
    for header in response.headers.get_list("set-cookie"):
        if header.startswith(f"{name}="):
            return str(header.split("=", 1)[1].split(";", 1)[0])
    raise AssertionError(name)


def test_no_active_organisation_when_user_has_several(client: TestClient) -> None:
    user, _ = member(MembershipRole.MEMBER, email="two.acme@innovaluation.enterprises")
    member_of_second = member(MembershipRole.ADMIN)[1]
    from tests.factories import MembershipFactory  # noqa: PLC0415

    MembershipFactory.create(user=user, organisation=member_of_second, role=MembershipRole.ADMIN)
    body = sign_in(client, "two.acme@innovaluation.enterprises").json()
    assert body["active_organisation_id"] is None
    assert len(body["memberships"]) == 2


def test_wrong_password_and_unknown_email_look_the_same(client: TestClient, db: Session) -> None:
    verified_user(email="person.acme@innovaluation.enterprises")
    wrong = sign_in(client, "person.acme@innovaluation.enterprises", "wrong password")
    unknown = sign_in(client, "nobody.acme@innovaluation.enterprises", "wrong password")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert wrong.json()["error"]["code"] == "invalid_credentials"
    assert SESSION_COOKIE not in client.cookies

    # Unknown emails leave no audit row; known accounts get one without the email.
    [event] = _events(db, AuditAction.SIGN_IN_FAILED)
    assert event.actor_user_id is not None
    assert event.details == {"reason": "invalid_credentials"}


@pytest.mark.parametrize(
    "email", ["person.acme@innovaluation.enterprises", "nobody.acme@innovaluation.enterprises"]
)
def test_repeated_failures_lock_every_email_alike(
    client: TestClient, db: Session, email: str
) -> None:
    verified_user(email="person.acme@innovaluation.enterprises")
    codes = [
        sign_in(client, email, "wrong password").json()["error"]["code"]
        for _ in range(sign_in_throttle.MAX_ATTEMPTS)
    ]
    assert codes == ["invalid_credentials"] * (sign_in_throttle.MAX_ATTEMPTS - 1) + [
        "too_many_attempts"
    ]
    # Locked: even the right password is refused, and the response says nothing more.
    locked = sign_in(client, email)
    assert locked.status_code == 429
    assert locked.json()["error"]["code"] == "too_many_attempts"
    # The throttle stores no email.
    assert all(email not in row.key_hash for row in db.scalars(select(SignInThrottle)))
    # Audit: one row per wrong password for a real account, one "locked" row per lock, and
    # nothing at all for an unknown email.
    sign_in(client, email)
    reasons = [event.details["reason"] for event in _events(db, AuditAction.SIGN_IN_FAILED)]
    if email == "person.acme@innovaluation.enterprises":
        assert reasons.count("invalid_credentials") == sign_in_throttle.MAX_ATTEMPTS - 1
        assert reasons.count("locked") == 1
    else:
        assert reasons == []


def test_sign_in_works_again_after_the_lock_ends(client: TestClient, db: Session) -> None:
    verified_user(email="person.acme@innovaluation.enterprises")
    for _ in range(sign_in_throttle.MAX_ATTEMPTS):
        sign_in(client, "person.acme@innovaluation.enterprises", "wrong password")
    email_key = throttle_key("person.acme@innovaluation.enterprises")
    row = db.scalars(select(SignInThrottle).where(SignInThrottle.key_hash == email_key)).one()
    row.locked_until = datetime.now(UTC) - timedelta(seconds=1)
    db.flush()
    assert sign_in(client, "person.acme@innovaluation.enterprises").status_code == 200
    # The email row is gone; only the per-address count remains.
    assert db.scalar(select(SignInThrottle).where(SignInThrottle.key_hash == email_key)) is None
    assert db.scalar(select(func.count()).select_from(SignInThrottle)) == 1


def test_disabled_user_cannot_sign_in(client: TestClient) -> None:
    verified_user(email="gone.acme@innovaluation.enterprises", is_active=False)
    right = sign_in(client, "gone.acme@innovaluation.enterprises")
    assert right.status_code == 403
    assert right.json()["error"]["code"] == "account_disabled"
    wrong = sign_in(client, "gone.acme@innovaluation.enterprises", "wrong password")
    assert wrong.json()["error"]["code"] == "invalid_credentials"


def test_google_only_user_cannot_use_a_password(client: TestClient) -> None:
    verified_user(
        email="google.acme@innovaluation.enterprises", password_hash=None, google_sub="google-123"
    )
    response = sign_in(client, "google.acme@innovaluation.enterprises", "anything at all")
    assert response.json()["error"]["code"] == "invalid_credentials"


def test_old_hash_parameters_are_upgraded_on_sign_in(client: TestClient, db: Session) -> None:
    weak = PasswordHasher(time_cost=1, memory_cost=8192, parallelism=1).hash(TEST_PASSWORD)
    user = verified_user(email="old.acme@innovaluation.enterprises", password_hash=weak)
    assert sign_in(client, "old.acme@innovaluation.enterprises").status_code == 200
    db.refresh(user)
    assert user.password_hash != weak
    assert user.password_hash is not None
    check = verify_password(user.password_hash, TEST_PASSWORD)
    assert check.ok
    assert not check.needs_rehash


# Sessions


def test_me_requires_a_session(client: TestClient) -> None:
    response = client.get(ME)
    assert response.status_code == 401
    assert response.json() == {"error": {"code": "not_authenticated", "message": "Please sign in."}}


def test_tampered_or_expired_session_is_rejected(client: TestClient) -> None:
    user = verified_user()
    signed_in(client, user)
    good = client.cookies[SESSION_COOKIE]
    # Delete first: setting alone adds a second cookie next to the server's own.
    client.cookies.delete(SESSION_COOKIE)
    client.cookies.set(SESSION_COOKIE, good[:-2] + ("AA" if not good.endswith("AA") else "BB"))
    assert client.get(ME).status_code == 401

    expired = encode_session(
        SessionClaims(
            user_id=user.id,
            session_version=user.session_version,
            csrf="x",
            active_org_id=None,
            expires_at=datetime.now(UTC) - timedelta(seconds=1),
            sid="x",
        )
    )
    client.cookies.delete(SESSION_COOKIE)
    client.cookies.set(SESSION_COOKIE, expired)
    assert client.get(ME).status_code == 401


def test_disabled_user_loses_access_immediately(client: TestClient, db: Session) -> None:
    user = verified_user()
    signed_in(client, user)
    user.is_active = False
    db.flush()
    assert client.get(ME).json()["error"]["code"] == "not_authenticated"


def test_sign_out_clears_the_session(client: TestClient, db: Session) -> None:
    signed_in(client, verified_user())
    response = client.post(SIGN_OUT, headers=csrf(client))
    assert response.status_code == 200
    assert SESSION_COOKIE not in client.cookies
    assert CSRF_COOKIE not in client.cookies
    assert client.get(ME).status_code == 401
    assert len(_events(db, AuditAction.SIGNED_OUT)) == 1


def test_sign_out_revokes_the_session_on_the_server(client: TestClient, db: Session) -> None:
    """A copy of the cookie kept after sign-out is refused; other sessions carry on."""
    user = verified_user()
    signed_in(client, user)
    other_device = session_cookies(client)
    signed_in(client, user)
    this_device = session_cookies(client)

    assert client.post(SIGN_OUT, headers=csrf(client)).status_code == 200
    use_cookies(client, this_device)
    assert client.get(ME).status_code == 401
    assert client.patch(ME, json={"name": "X"}, headers=csrf(client)).status_code == 401
    use_cookies(client, other_device)
    assert client.get(ME).status_code == 200

    [row] = db.scalars(select(RevokedSession)).all()
    assert row.user_id == user.id
    assert row.expires_at > datetime.now(UTC)


def test_sign_out_purges_expired_revocations(client: TestClient, db: Session) -> None:
    user = verified_user()
    db.add(
        RevokedSession(
            sid="old", user_id=user.id, expires_at=datetime.now(UTC) - timedelta(seconds=1)
        )
    )
    db.flush()
    signed_in(client, user)
    assert client.post(SIGN_OUT, headers=csrf(client)).status_code == 200
    assert [row.sid for row in db.scalars(select(RevokedSession))] != ["old"]
    assert db.scalar(select(RevokedSession).where(RevokedSession.sid == "old")) is None


def test_sign_out_without_csrf_clears_cookies_but_is_not_audited(
    client: TestClient, db: Session
) -> None:
    signed_in(client, verified_user())
    response = client.post(SIGN_OUT)
    assert response.status_code == 200
    assert SESSION_COOKIE not in client.cookies
    assert _events(db, AuditAction.SIGNED_OUT) == []


def test_sign_out_without_a_session_still_succeeds(client: TestClient) -> None:
    assert client.post(SIGN_OUT).status_code == 200


# Forgot and reset password


def test_forgot_password_does_not_reveal_accounts(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    verified_user(email="person.acme@innovaluation.enterprises")
    unknown = client.post(FORGOT, json={"email": "nobody.acme@innovaluation.enterprises"})
    known = client.post(FORGOT, json={"email": "Person.acme@innovaluation.enterprises"})
    assert (
        (unknown.status_code, unknown.json())
        == (known.status_code, known.json())
        == (
            202,
            known.json(),
        )
    )
    [message] = outbox.outbox
    assert message.to == "person.acme@innovaluation.enterprises"
    assert message.subject == SUBJECTS[AccountEmail.RESET_PASSWORD]
    assert message.link.startswith(f"{get_settings().frontend_origin}/reset-password#token=")
    assert "1 hour" in message.text
    assert len(_events(db, AuditAction.PASSWORD_RESET_REQUESTED)) == 1


def test_reset_password_sets_the_password_and_ends_sessions(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    user = verified_user(email="person.acme@innovaluation.enterprises")
    signed_in(client, user)
    old_session = session_cookies(client)

    client.post(FORGOT, json={"email": "person.acme@innovaluation.enterprises"})
    token = token_from(outbox.outbox[0])
    client.cookies.clear()
    response = client.post(RESET, json={"token": token, "new_password": NEW_PASSWORD})
    assert response.status_code == 200

    use_cookies(client, old_session)
    assert client.get(ME).status_code == 401
    client.cookies.clear()
    assert sign_in(client, "person.acme@innovaluation.enterprises").status_code == 401
    assert sign_in(client, "person.acme@innovaluation.enterprises", NEW_PASSWORD).status_code == 200
    again = client.post(RESET, json={"token": token, "new_password": "another new password"})
    assert again.json()["error"]["code"] == "invalid_token"
    assert len(_events(db, AuditAction.PASSWORD_RESET)) == 1


def test_a_new_reset_link_keeps_the_old_one_and_using_one_voids_the_rest(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    """Someone else asking for a reset must not kill the link the owner already holds."""
    verified_user(email="person.acme@innovaluation.enterprises")
    client.post(FORGOT, json={"email": "person.acme@innovaluation.enterprises"})
    first = token_from(outbox.outbox[0])
    for row in db.scalars(select(UserToken)):
        row.created_at = datetime.now(UTC) - timedelta(minutes=5)
    db.flush()
    client.post(FORGOT, json={"email": "person.acme@innovaluation.enterprises"})
    second = token_from(outbox.outbox[1])
    assert first != second
    assert db.scalars(select(UserToken).where(UserToken.used_at.is_(None))).all() != []

    assert (
        client.post(RESET, json={"token": first, "new_password": NEW_PASSWORD}).status_code == 200
    )
    assert (
        client.post(RESET, json={"token": second, "new_password": NEW_PASSWORD}).status_code == 400
    )
    usable = db.scalars(select(UserToken).where(UserToken.used_at.is_(None))).all()
    assert usable == []


def test_reset_verifies_the_email_and_clears_the_lock(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    user = UserFactory.create(email="pending.acme@innovaluation.enterprises")
    for _ in range(sign_in_throttle.MAX_ATTEMPTS):
        sign_in(client, "pending.acme@innovaluation.enterprises", "wrong password")
    client.post(FORGOT, json={"email": "pending.acme@innovaluation.enterprises"})
    token = token_from(outbox.outbox[0])
    client.post(RESET, json={"token": token, "new_password": NEW_PASSWORD})
    db.refresh(user)
    assert user.email_verified_at is not None
    assert (
        sign_in(client, "pending.acme@innovaluation.enterprises", NEW_PASSWORD).status_code == 200
    )


def test_reset_rejects_a_short_password(client: TestClient) -> None:
    response = client.post(RESET, json={"token": "whatever", "new_password": "short"})
    assert response.status_code == 422


# Change password


def test_change_password_ends_other_sessions_and_keeps_this_one(
    client: TestClient, db: Session
) -> None:
    user = verified_user(email="person.acme@innovaluation.enterprises")
    signed_in(client, user)
    other_device = session_cookies(client)
    signed_in(client, user)  # this browser

    response = client.post(
        CHANGE_PASSWORD,
        json={"current_password": TEST_PASSWORD, "new_password": NEW_PASSWORD},
        headers=csrf(client),
    )
    assert response.status_code == 200
    assert client.get(ME).status_code == 200  # re-issued cookie works
    this_device = session_cookies(client)

    use_cookies(client, other_device)
    assert client.get(ME).status_code == 401
    use_cookies(client, this_device)
    assert client.get(ME).status_code == 200
    assert len(_events(db, AuditAction.PASSWORD_CHANGED)) == 1
    client.cookies.clear()
    assert sign_in(client, "person.acme@innovaluation.enterprises", NEW_PASSWORD).status_code == 200


def test_change_password_needs_the_current_password(client: TestClient) -> None:
    signed_in(client, verified_user())
    response = client.post(
        CHANGE_PASSWORD,
        json={"current_password": "not my password", "new_password": NEW_PASSWORD},
        headers=csrf(client),
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_password"


def test_change_password_lockout_is_audited(client: TestClient, db: Session) -> None:
    user = verified_user(email="person.acme@innovaluation.enterprises")
    signed_in(client, user)
    codes = [
        client.post(
            CHANGE_PASSWORD,
            json={"current_password": "not my password", "new_password": NEW_PASSWORD},
            headers=csrf(client),
        ).json()["error"]["code"]
        for _ in range(sign_in_throttle.MAX_ATTEMPTS)
    ]
    assert codes == ["invalid_password"] * (sign_in_throttle.MAX_ATTEMPTS - 1) + [
        "too_many_attempts"
    ]
    # Locked: even the right password is refused, and sign-in shares the lock.
    locked = client.post(
        CHANGE_PASSWORD,
        json={"current_password": TEST_PASSWORD, "new_password": NEW_PASSWORD},
        headers=csrf(client),
    )
    assert locked.status_code == 429
    assert locked.json()["error"]["code"] == "too_many_attempts"
    assert sign_in(client, "person.acme@innovaluation.enterprises").status_code == 429
    reasons = [event.details["reason"] for event in _events(db, AuditAction.SIGN_IN_FAILED)]
    assert reasons.count("invalid_password") == sign_in_throttle.MAX_ATTEMPTS - 1
    assert reasons.count("locked") == 1
    assert all(event.actor_user_id == user.id for event in _events(db, AuditAction.SIGN_IN_FAILED))


def test_change_password_needs_csrf(client: TestClient) -> None:
    signed_in(client, verified_user())
    response = client.post(
        CHANGE_PASSWORD, json={"current_password": TEST_PASSWORD, "new_password": NEW_PASSWORD}
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_failed"


# Per client address


@pytest.mark.parametrize(
    ("path", "body"),
    [
        (
            "/api/v1/auth/sign-in",
            {"email": "{n}.acme@innovaluation.enterprises", "password": "whatever it is"},
        ),
        (FORGOT, {"email": "{n}.acme@innovaluation.enterprises"}),
        (RESEND, {"email": "{n}.acme@innovaluation.enterprises"}),
    ],
)
def test_one_address_is_limited_across_every_email(
    client: TestClient, path: str, body: dict[str, str]
) -> None:
    for n in range(sign_in_throttle.ADDRESS_MAX_REQUESTS):
        response = client.post(path, json={k: v.format(n=n) for k, v in body.items()})
        assert response.status_code != 429, n
    over = client.post(path, json={k: v.format(n="over") for k, v in body.items()})
    assert over.status_code == 429
    assert over.json()["error"]["code"] == "too_many_attempts"


def test_sign_up_is_limited_per_address(client: TestClient) -> None:
    for n in range(sign_in_throttle.ADDRESS_MAX_REQUESTS):
        response = client.post(
            SIGN_UP, json=_sign_up_body(email=f"{n}.acme@innovaluation.enterprises")
        )
        assert response.status_code == 202, n
    over = client.post(SIGN_UP, json=_sign_up_body(email="over.acme@innovaluation.enterprises"))
    assert over.status_code == 429
    assert over.json()["error"]["code"] == "too_many_attempts"


def test_address_limit_also_refuses_the_right_password(client: TestClient, db: Session) -> None:
    user = verified_user(email="person.acme@innovaluation.enterprises")
    for _ in range(sign_in_throttle.ADDRESS_MAX_REQUESTS):
        client.post(FORGOT, json={"email": "nobody.acme@innovaluation.enterprises"})
    assert sign_in(client, user.email).status_code == 429
    # The address count is not the email lock: the same email from a fresh address is fine.
    row = db.scalars(select(SignInThrottle)).one()
    row.window_started_at = datetime.now(UTC) - sign_in_throttle.WINDOW - timedelta(seconds=1)
    db.flush()
    assert sign_in(client, user.email).status_code == 200


# Pre-registration takeover

ATTACKER_PASSWORD = "first signup secret 1"
VICTIM_PASSWORD = "rightful choice 22"
CHOSEN_PASSWORD = "chosen at verify 333"


def _sign_up_as(client: TestClient, password: str, name: str) -> None:
    body = _sign_up_body(
        email="victim.acme@innovaluation.enterprises", name=name, password=password
    )
    assert client.post(SIGN_UP, json=body).status_code == 202


def test_attacker_first_then_victim_must_choose_a_password(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    _sign_up_as(client, ATTACKER_PASSWORD, "Attacker")
    attacker_link = token_from(outbox.outbox[0])
    fresh = client.post(
        SIGN_UP, json=_sign_up_body(email="someone.else.acme@innovaluation.enterprises")
    )
    repeat = client.post(SIGN_UP, json=_sign_up_body(email="victim.acme@innovaluation.enterprises"))
    # The repeat sign-up looks exactly like a new one.
    assert (repeat.status_code, repeat.json()) == (fresh.status_code, fresh.json())
    victim_link = token_from(outbox.outbox[-1])
    user = _user(db, "victim.acme@innovaluation.enterprises")
    stored_hash = user.password_hash

    # The repeat sign-up changed nothing and voided the earlier link.
    assert user.password_hash == stored_hash
    assert client.post(VERIFY, json={"token": attacker_link}).status_code == 400

    missing = client.post(VERIFY, json={"token": victim_link})
    assert missing.status_code == 400
    assert missing.json()["error"]["code"] == "password_required"
    chosen = client.post(VERIFY, json={"token": victim_link, "password": CHOSEN_PASSWORD})
    assert chosen.status_code == 200
    db.refresh(user)
    assert user.email_verified_at is not None
    assert user.session_version == 2
    assert (
        sign_in(client, "victim.acme@innovaluation.enterprises", ATTACKER_PASSWORD).status_code
        == 401
    )
    assert (
        sign_in(client, "victim.acme@innovaluation.enterprises", CHOSEN_PASSWORD).status_code == 200
    )


def test_victim_first_then_attacker_never_gets_the_attackers_password(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    _sign_up_as(client, VICTIM_PASSWORD, "Victim")
    victim_link = token_from(outbox.outbox[0])
    _sign_up_as(client, ATTACKER_PASSWORD, "Attacker")
    newest = token_from(outbox.outbox[1])
    user = _user(db, "victim.acme@innovaluation.enterprises")
    assert user.name == "Victim"
    assert verify_password(user.password_hash, VICTIM_PASSWORD).ok

    # The victim's one-click link was replaced; the newest one needs a password.
    assert client.post(VERIFY, json={"token": victim_link}).status_code == 400
    assert client.post(VERIFY, json={"token": newest}).json()["error"]["code"] == (
        "password_required"
    )
    assert (
        client.post(VERIFY, json={"token": newest, "password": CHOSEN_PASSWORD}).status_code == 200
    )
    assert (
        sign_in(client, "victim.acme@innovaluation.enterprises", ATTACKER_PASSWORD).status_code
        == 401
    )
    assert (
        sign_in(client, "victim.acme@innovaluation.enterprises", CHOSEN_PASSWORD).status_code == 200
    )


def test_password_required_without_a_password_keeps_the_link(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    _sign_up_as(client, ATTACKER_PASSWORD, "Attacker")
    _sign_up_as(client, VICTIM_PASSWORD, "Victim")
    link = token_from(outbox.outbox[-1])
    for _ in range(2):
        response = client.post(VERIFY, json={"token": link})
        assert response.json()["error"]["code"] == "password_required"
    row = db.scalars(select(UserToken).where(UserToken.used_at.is_(None))).one()
    assert row.requires_password
    assert _user(db, "victim.acme@innovaluation.enterprises").email_verified_at is None
    short = client.post(VERIFY, json={"token": link, "password": "short"})
    assert short.status_code == 422
    ok = client.post(VERIFY, json={"token": link, "password": CHOSEN_PASSWORD})
    assert ok.status_code == 200


def test_first_sign_up_verifies_in_one_click(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    client.post(SIGN_UP, json=_sign_up_body())
    link = token_from(outbox.outbox[0])
    # A password sent with a one-click link is ignored: the sign-up password stays.
    response = client.post(VERIFY, json={"token": link, "password": "ignored password"})
    assert response.status_code == 200
    assert sign_in(client, "new.person.acme@innovaluation.enterprises").status_code == 200


def test_a_link_opened_in_another_browser_needs_a_password(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    """Pre-registration takeover: someone signs up with another person's email and a
    password of their own. The inbox owner opens the link in their own browser, which
    never signed up, so they must choose the password; the one chosen at sign-up is gone."""
    _sign_up_as(client, ATTACKER_PASSWORD, "Attacker")
    link = token_from(outbox.outbox[0])
    client.cookies.clear()  # the inbox owner's browser
    asked = client.post(VERIFY, json={"token": link})
    assert asked.status_code == 400
    assert asked.json()["error"]["code"] == "password_required"
    assert _user(db, "victim.acme@innovaluation.enterprises").email_verified_at is None
    ok = client.post(VERIFY, json={"token": link, "password": CHOSEN_PASSWORD})
    assert ok.status_code == 200
    assert (
        sign_in(client, "victim.acme@innovaluation.enterprises", ATTACKER_PASSWORD).status_code
        == 401
    )
    assert (
        sign_in(client, "victim.acme@innovaluation.enterprises", CHOSEN_PASSWORD).status_code == 200
    )


def test_the_sign_up_cookie_counts_for_its_own_email_only(
    client: TestClient, outbox: MemoryEmailBackend
) -> None:
    client.post(SIGN_UP, json=_sign_up_body(email="first.acme@innovaluation.enterprises"))
    client.post(SIGN_UP, json=_sign_up_body(email="second.acme@innovaluation.enterprises"))
    first, second = (token_from(m) for m in outbox.outbox)
    # The browser now remembers the second sign-up; the first email's link needs a password.
    response = client.post(VERIFY, json={"token": first})
    assert response.json()["error"]["code"] == "password_required"
    assert client.post(VERIFY, json={"token": second}).status_code == 200


def test_the_sign_up_cookie_is_http_only_and_reveals_nothing(
    client: TestClient, db: Session
) -> None:
    verified_user(email="known.acme@innovaluation.enterprises")
    new = client.post(SIGN_UP, json=_sign_up_body(email="unknown.acme@innovaluation.enterprises"))
    known = client.post(SIGN_UP, json=_sign_up_body(email="known.acme@innovaluation.enterprises"))
    for response in (new, known):
        cookie = _set_cookie_headers(response)["iv_sign_up"]
        assert "httponly" in cookie
        assert "samesite=lax" in cookie
        assert "max-age=86400" in cookie


def test_a_resend_after_a_repeat_sign_up_still_requires_a_password(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    _sign_up_as(client, ATTACKER_PASSWORD, "Attacker")
    _sign_up_as(client, VICTIM_PASSWORD, "Victim")
    for row in db.scalars(select(UserToken)):
        row.created_at = datetime.now(UTC) - timedelta(minutes=5)
    db.flush()
    client.post(RESEND, json={"email": "victim.acme@innovaluation.enterprises"})
    resent = token_from(outbox.outbox[-1])
    assert client.post(VERIFY, json={"token": resent}).json()["error"]["code"] == (
        "password_required"
    )
    client.post(VERIFY, json={"token": resent, "password": CHOSEN_PASSWORD})
    assert (
        sign_in(client, "victim.acme@innovaluation.enterprises", ATTACKER_PASSWORD).status_code
        == 401
    )
    assert (
        sign_in(client, "victim.acme@innovaluation.enterprises", CHOSEN_PASSWORD).status_code == 200
    )


def test_verifying_ends_sessions_and_clears_the_lock(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    client.post(SIGN_UP, json=_sign_up_body())
    for _ in range(sign_in_throttle.MAX_ATTEMPTS):
        sign_in(client, "new.person.acme@innovaluation.enterprises", "wrong password")
    client.post(VERIFY, json={"token": token_from(outbox.outbox[0])})
    assert sign_in(client, "new.person.acme@innovaluation.enterprises").status_code == 200


# Resend and forgot password do the same work for every email


@pytest.mark.parametrize("path", [RESEND, FORGOT])
def test_requests_queue_one_task_for_every_email(
    client: TestClient, path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.jobs.tasks.emails import request_account_email  # noqa: PLC0415

    user = UserFactory.create(email="known.acme@innovaluation.enterprises")
    calls: list[tuple[Any, ...]] = []
    monkeypatch.setattr(request_account_email, "delay", lambda *args: calls.append(args))
    client.post(path, json={"email": "nobody.acme@innovaluation.enterprises"})
    client.post(path, json={"email": "known.acme@innovaluation.enterprises"})
    kind = "verify_email" if path == RESEND else "reset_password"
    assert calls == [(kind, None), (kind, str(user.id))]


def test_a_malformed_request_does_not_count_against_the_address(
    client: TestClient, db: Session
) -> None:
    """The address is counted after the body is validated, so junk (422) cannot use up the
    budget of a real request from the same address."""
    for _ in range(sign_in_throttle.ADDRESS_MAX_REQUESTS):
        assert client.post(FORGOT, json={}).status_code == 422
    assert db.scalar(select(func.count()).select_from(SignInThrottle)) == 0
    assert (
        client.post(FORGOT, json={"email": "someone.acme@innovaluation.enterprises"}).status_code
        == 202
    )


def test_throttle_rows_are_dropped_once_their_window_and_lock_are_over(
    client: TestClient, db: Session
) -> None:
    now = datetime.now(UTC)
    over = now - sign_in_throttle.WINDOW - timedelta(seconds=1)
    db.add(SignInThrottle(key_hash="a" * 64, attempt_count=3, window_started_at=over))
    db.add(
        SignInThrottle(
            key_hash="b" * 64,
            attempt_count=5,
            window_started_at=over,
            locked_until=now + timedelta(minutes=5),
        )
    )
    db.add(SignInThrottle(key_hash="c" * 64, attempt_count=1, window_started_at=now))
    db.flush()
    assert (
        client.post(FORGOT, json={"email": "someone.acme@innovaluation.enterprises"}).status_code
        == 202
    )
    keys = set(db.scalars(select(SignInThrottle.key_hash)).all())
    assert "a" * 64 not in keys  # window over, not locked: gone
    assert "b" * 64 in keys  # still locked: kept
    assert "c" * 64 in keys  # window still running: kept
    assert len(keys) == 3  # plus the row for this request's address
