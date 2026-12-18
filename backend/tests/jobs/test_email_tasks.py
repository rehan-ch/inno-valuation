"""The account email task, run eagerly (task_always_eager in tests)."""

import io
import json
import logging
import urllib.parse
import uuid
import webbrowser
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar

import pytest
import resend
from fastapi.testclient import TestClient
from resend.exceptions import ResendError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import invitation_token_value, user_token_value
from app.core.settings import get_settings
from app.emails.backends import (
    DevSmtpEmailBackend,
    EmailNotConfiguredError,
    LogEmailBackend,
    MemoryEmailBackend,
    ResendEmailBackend,
    get_email_backend,
    override_email_backend,
)
from app.jobs.celery_app import celery_app
from app.jobs.tasks.emails import (
    QUEUED,
    SENT,
    SKIPPED,
    request_account_email,
    send_account_email,
    send_organisation_email,
)
from app.models import UserToken
from app.models.enums import OrganisationStatus, UserTokenPurpose
from app.services import user_tokens
from app.services.audit import AuditAction
from tests.factories import (
    TEST_PASSWORD,
    AuditEventFactory,
    ConsultantGrantFactory,
    InvitationFactory,
    OrganisationFactory,
    UserFactory,
)


def _verify_token(db: Session, **user_kwargs: Any) -> tuple[str, str]:
    user = UserFactory.create(**user_kwargs)
    token = user_tokens.issue(db, user, UserTokenPurpose.VERIFY_EMAIL)
    assert token is not None
    return str(user.id), str(token.id)


def test_sends_the_verification_link(db: Session, outbox: MemoryEmailBackend) -> None:
    user_id, token_id = _verify_token(db, email="person.acme@innovaluation.enterprises")
    assert send_account_email.delay("verify_email", user_id, token_id).get() == SENT
    [message] = outbox.outbox
    assert message.to == "person.acme@innovaluation.enterprises"
    assert user_token_value(uuid.UUID(token_id)) in message.link


def test_skips_a_used_or_expired_token(db: Session, outbox: MemoryEmailBackend) -> None:
    user_id, token_id = _verify_token(db)
    token = db.get(UserToken, uuid.UUID(token_id))
    assert token is not None
    token.used_at = datetime.now(UTC)
    db.flush()
    assert send_account_email.delay("verify_email", user_id, token_id).get() == SKIPPED
    token.used_at = None
    token.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.flush()
    assert send_account_email.delay("verify_email", user_id, token_id).get() == SKIPPED
    assert outbox.outbox == []


def test_skips_a_token_of_another_user_or_purpose(db: Session, outbox: MemoryEmailBackend) -> None:
    _, token_id = _verify_token(db)
    other = UserFactory.create()
    assert send_account_email.delay("verify_email", str(other.id), token_id).get() == SKIPPED
    owner_id, _ = _verify_token(db)
    assert send_account_email.delay("reset_password", owner_id, token_id).get() == SKIPPED
    assert outbox.outbox == []


def test_skips_a_disabled_user(db: Session, outbox: MemoryEmailBackend) -> None:
    user_id, token_id = _verify_token(db, is_active=False)
    assert send_account_email.delay("verify_email", user_id, token_id).get() == SKIPPED
    assert outbox.outbox == []


def test_sends_the_already_registered_notice(db: Session, outbox: MemoryEmailBackend) -> None:
    user = UserFactory.create()
    event = AuditEventFactory.create(
        actor_user_id=user.id, action=AuditAction.SIGN_UP_EXISTING_EMAIL.value
    )
    result = send_account_email.delay("already_registered", str(user.id), str(event.id)).get()
    assert result == SENT
    assert outbox.outbox[0].link.endswith("/sign-in")


def test_already_registered_checks_its_audit_event(db: Session, outbox: MemoryEmailBackend) -> None:
    user = UserFactory.create()
    other = UserFactory.create()
    wrong_action = AuditEventFactory.create(actor_user_id=user.id, action="user.signed_in")
    wrong_actor = AuditEventFactory.create(
        actor_user_id=other.id, action=AuditAction.SIGN_UP_EXISTING_EMAIL.value
    )
    for ref in (wrong_action.id, wrong_actor.id, uuid.uuid4()):
        result = send_account_email.delay("already_registered", str(user.id), str(ref)).get()
        assert result == SKIPPED
    assert outbox.outbox == []


def test_request_task_skips_unknown_emails(outbox: MemoryEmailBackend) -> None:
    assert request_account_email.delay("reset_password", None).get() == SKIPPED
    assert outbox.outbox == []


def test_request_task_issues_and_sends_a_reset_link(
    db: Session, outbox: MemoryEmailBackend
) -> None:
    user = UserFactory.create(email="reset.acme@innovaluation.enterprises")
    assert request_account_email.delay("reset_password", str(user.id)).get() == QUEUED
    [message] = outbox.outbox
    assert "/reset-password#token=" in message.link
    # A re-delivered task hits the rate limit and sends nothing more.
    assert request_account_email.delay("reset_password", str(user.id)).get() == SKIPPED
    assert len(outbox.outbox) == 1


def test_request_task_queues_the_send_as_its_own_task(
    db: Session, outbox: MemoryEmailBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The send runs as a queued task, not a direct call, so it keeps its retries."""
    user = UserFactory.create()
    queued: list[tuple[Any, ...]] = []
    monkeypatch.setattr(send_account_email, "delay", lambda *args: queued.append(args))
    assert request_account_email.delay("verify_email", str(user.id)).get() == QUEUED
    [token] = db.scalars(select(UserToken).where(UserToken.user_id == user.id)).all()
    assert queued == [("verify_email", str(user.id), str(token.id))]
    assert outbox.outbox == []


# Provider errors are retried


class _FlakyBackend(MemoryEmailBackend):
    """Fails the first ``failures`` sends the way Resend does, then delivers."""

    def __init__(self, failures: int) -> None:
        super().__init__()
        self.failures = failures
        self.attempts = 0

    def send(self, message: Any, *, idempotency_key: str) -> None:
        self.attempts += 1
        if self.attempts <= self.failures:
            raise ResendError(
                code=500,
                error_type="internal_server_error",
                message="Try again later",
                suggested_action="Retry",
            )
        super().send(message, idempotency_key=idempotency_key)


@pytest.fixture
def eager_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let eager tasks retry. With ``task_eager_propagates`` on, Celery re-raises a retry
    before handling it, so an eager task never runs again; off, ``apply`` re-runs it the
    way a worker would, and a task that gives up still raises from ``get``."""
    monkeypatch.setattr(celery_app.conf, "task_eager_propagates", False)


@pytest.fixture
def flaky(outbox: MemoryEmailBackend, eager_retries: None) -> Iterator[_FlakyBackend]:
    """The provider fails once, then delivers. Replaces ``outbox`` for the test."""
    backend = _FlakyBackend(failures=1)
    override_email_backend(backend)
    try:
        yield backend
    finally:
        override_email_backend(outbox)


def test_forgot_password_email_survives_a_provider_error(db: Session, flaky: _FlakyBackend) -> None:
    user = UserFactory.create(email="reset.acme@innovaluation.enterprises")
    assert request_account_email.delay("reset_password", str(user.id)).get() == QUEUED
    assert flaky.attempts == 2
    [message] = flaky.outbox
    assert message.to == "reset.acme@innovaluation.enterprises"
    assert "/reset-password#token=" in message.link
    # The retry re-sent the same token: no second token, and the cooldown was not hit.
    [token] = db.scalars(select(UserToken).where(UserToken.user_id == user.id)).all()
    assert user_token_value(token.id) in message.link


def test_sign_up_email_survives_a_provider_error(
    client: TestClient, db: Session, flaky: _FlakyBackend
) -> None:
    response = client.post(
        "/api/v1/auth/sign-up",
        json={
            "email": "new.person.acme@innovaluation.enterprises",
            "name": "New Person",
            "password": TEST_PASSWORD,
            "accepted_terms": True,
        },
    )
    assert response.status_code < 300, response.text
    assert flaky.attempts == 2
    [message] = flaky.outbox
    assert message.to == "new.person.acme@innovaluation.enterprises"
    assert "/verify-email#token=" in message.link


@pytest.mark.usefixtures("eager_retries")
def test_a_provider_that_keeps_failing_gives_up(db: Session, outbox: MemoryEmailBackend) -> None:
    backend = _FlakyBackend(failures=10)
    override_email_backend(backend)
    try:
        user_id, token_id = _verify_token(db)
        with pytest.raises(ResendError):
            send_account_email.delay("verify_email", user_id, token_id).get()
    finally:
        override_email_backend(outbox)
    assert backend.attempts == 4  # the first try plus max_retries
    assert backend.outbox == []


def test_request_task_refuses_other_kinds(db: Session) -> None:
    user = UserFactory.create()
    with pytest.raises(ValueError, match="cannot be requested"):
        request_account_email.delay("already_registered", str(user.id)).get()


def test_rejects_an_unknown_kind(db: Session) -> None:
    user = UserFactory.create()
    with pytest.raises(ValueError, match="not a valid"):
        send_account_email.delay("newsletter", str(user.id), str(user.id)).get()


# Backend selection


@pytest.fixture
def no_override() -> Any:
    override_email_backend(None)
    yield
    override_email_backend(None)


@pytest.mark.usefixtures("no_override")
def test_log_backend_in_development(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, db: Session
) -> None:
    monkeypatch.setattr(get_settings(), "resend_api_key", "")
    assert isinstance(get_email_backend(), LogEmailBackend)
    user_id, token_id = _verify_token(db, email="dev.acme@innovaluation.enterprises")
    with caplog.at_level(logging.INFO, logger="app.emails.backends"):
        send_account_email.delay("verify_email", user_id, token_id).get()
    [record] = [r for r in caplog.records if r.name == "app.emails.backends"]
    assert "dev.acme@innovaluation.enterprises" in record.getMessage()
    assert "/verify-email#token=" in record.getMessage()


@pytest.mark.usefixtures("no_override")
@pytest.mark.parametrize("environment", ["staging", "production"])
def test_deployed_without_key_fails_loudly(
    monkeypatch: pytest.MonkeyPatch, db: Session, environment: str
) -> None:
    monkeypatch.setattr(get_settings(), "resend_api_key", "")
    monkeypatch.setattr(get_settings(), "environment", environment)
    with pytest.raises(EmailNotConfiguredError):
        get_email_backend()
    user_id, token_id = _verify_token(db)
    with pytest.raises(EmailNotConfiguredError):
        send_account_email.delay("verify_email", user_id, token_id).get()


@pytest.mark.usefixtures("no_override")
def test_log_backend_refuses_to_run_when_deployed(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.emails.messages import render_already_registered  # noqa: PLC0415

    monkeypatch.setattr(get_settings(), "environment", "production")
    message = render_already_registered(
        to="a.acme@innovaluation.enterprises", origin="https://app.example.com"
    )
    with pytest.raises(EmailNotConfiguredError):
        LogEmailBackend().send(message, idempotency_key="k")


@pytest.mark.usefixtures("no_override")
def test_resend_backend_when_key_is_set(monkeypatch: pytest.MonkeyPatch, db: Session) -> None:
    monkeypatch.setattr(get_settings(), "resend_api_key", "re_test_key")
    sent: list[tuple[Any, Any]] = []
    monkeypatch.setattr(
        resend.Emails, "send", lambda params, options=None: sent.append((params, options))
    )
    assert isinstance(get_email_backend(), ResendEmailBackend)

    user_id, token_id = _verify_token(db, email="real.acme@innovaluation.enterprises")
    send_account_email.delay("verify_email", user_id, token_id).get()
    [(params, options)] = sent
    assert params["to"] == ["real.acme@innovaluation.enterprises"]
    assert params["from"] == get_settings().email_from
    assert params["html"]
    assert params["text"]
    assert options == {"idempotency_key": f"verify_email:{token_id}"}


class _FakeSmtp:
    """Stands in for smtplib.SMTP and records what would have reached the mail catcher."""

    delivered: ClassVar[list[Any]] = []

    def __init__(self, host: str, port: int, timeout: float) -> None:
        self.address = (host, port)

    def __enter__(self) -> "_FakeSmtp":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def send_message(self, mime: Any) -> None:
        _FakeSmtp.delivered.append((self.address, mime))


def _fake_mailpit(monkeypatch: pytest.MonkeyPatch, *, found: bool = True) -> list[str]:
    """Answer Mailpit's search API from memory; returns the searches and the tabs opened."""
    events: list[str] = []

    def urlopen(url: str, timeout: float) -> io.BytesIO:
        events.append(f"search {url}")
        hits = [{"ID": "MSG123"}] if found else []
        return io.BytesIO(json.dumps({"messages": hits}).encode())

    def open_new_tab(url: str) -> bool:
        events.append(f"tab {url}")
        return True

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setattr("webbrowser.open_new_tab", open_new_tab)
    return events


@pytest.mark.usefixtures("no_override")
def test_development_delivers_to_the_local_mail_catcher_and_opens_it(
    monkeypatch: pytest.MonkeyPatch, db: Session
) -> None:
    monkeypatch.setattr(get_settings(), "resend_api_key", "")
    monkeypatch.setattr(get_settings(), "environment", "development")
    monkeypatch.setattr("smtplib.SMTP", _FakeSmtp)
    _FakeSmtp.delivered = []
    events = _fake_mailpit(monkeypatch)
    assert isinstance(get_email_backend(), DevSmtpEmailBackend)

    user_id, token_id = _verify_token(db, email="dev.acme@innovaluation.enterprises")
    send_account_email.delay("verify_email", user_id, token_id).get()

    [(address, mime)] = _FakeSmtp.delivered
    assert address == (get_settings().dev_smtp_host, get_settings().dev_smtp_port)
    assert mime["To"] == "dev.acme@innovaluation.enterprises"
    assert mime["Subject"].startswith("Confirm your email")
    parts = {part.get_content_type(): part.get_content() for part in mime.iter_parts()}
    assert set(parts) == {"text/plain", "text/html"}
    assert "/verify-email#token=" in parts["text/plain"]
    assert "/verify-email#token=" in parts["text/html"]

    # Found by its own Message-ID, then opened in a new tab: this email, not just the newest.
    search, tab = events
    assert urllib.parse.quote(mime["Message-ID"]) in search
    assert tab == f"tab {get_settings().dev_mail_web_url}/view/MSG123"


def _already_registered() -> Any:
    from app.emails.messages import render_already_registered  # noqa: PLC0415

    return render_already_registered(
        to="a.acme@innovaluation.enterprises", origin="http://localhost:3000"
    )


@pytest.mark.usefixtures("no_override")
def test_no_tab_when_opening_is_switched_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("smtplib.SMTP", _FakeSmtp)
    events = _fake_mailpit(monkeypatch)
    backend = DevSmtpEmailBackend("localhost", 1026, "x@localhost", open_in_browser=False)

    backend.send(_already_registered(), idempotency_key="k")

    assert events == []


@pytest.mark.usefixtures("no_override")
def test_an_email_mailpit_cannot_find_opens_no_tab(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("smtplib.SMTP", _FakeSmtp)
    events = _fake_mailpit(monkeypatch, found=False)
    backend = DevSmtpEmailBackend("localhost", 1026, "x@localhost", open_in_browser=True)

    backend.send(_already_registered(), idempotency_key="k")

    assert [e.split()[0] for e in events] == ["search"]


@pytest.mark.usefixtures("no_override")
def test_a_failing_browser_never_breaks_the_send(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("smtplib.SMTP", _FakeSmtp)
    _fake_mailpit(monkeypatch)

    def no_browser(url: str) -> bool:
        raise webbrowser.Error("no runnable browser")

    monkeypatch.setattr("webbrowser.open_new_tab", no_browser)
    backend = DevSmtpEmailBackend("localhost", 1026, "x@localhost", open_in_browser=True)

    backend.send(_already_registered(), idempotency_key="k")  # does not raise


@pytest.mark.usefixtures("no_override")
def test_a_stopped_mail_catcher_only_warns(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from app.emails.messages import render_already_registered  # noqa: PLC0415

    def refuse(*args: object, **kwargs: object) -> None:
        raise ConnectionRefusedError

    monkeypatch.setattr("smtplib.SMTP", refuse)
    message = render_already_registered(
        to="a.acme@innovaluation.enterprises", origin="http://localhost:3000"
    )
    with caplog.at_level(logging.INFO, logger="app.emails.backends"):
        DevSmtpEmailBackend("localhost", 1026, "x@localhost").send(message, idempotency_key="k")

    levels = [r.levelname for r in caplog.records if r.name == "app.emails.backends"]
    assert levels == ["INFO", "WARNING"]  # the link is still in the log line


@pytest.mark.usefixtures("no_override")
def test_dev_smtp_backend_refuses_to_run_when_deployed(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.emails.messages import render_already_registered  # noqa: PLC0415

    monkeypatch.setattr(get_settings(), "environment", "production")
    message = render_already_registered(
        to="a.acme@innovaluation.enterprises", origin="https://app.example.com"
    )
    with pytest.raises(EmailNotConfiguredError):
        DevSmtpEmailBackend("localhost", 1026, "x@localhost").send(message, idempotency_key="k")


# Team emails


def test_sends_an_invitation(db: Session, outbox: MemoryEmailBackend) -> None:
    invitation = InvitationFactory.create(email="guest.acme@innovaluation.enterprises")
    result = send_organisation_email.delay("invitation", str(invitation.id)).get()
    assert result == SENT
    [message] = outbox.outbox
    assert message.to == "guest.acme@innovaluation.enterprises"
    assert invitation_token_value(invitation.id) in message.link


@pytest.mark.parametrize(
    "change",
    [
        {"revoked_at": datetime.now(UTC)},
        {"accepted_at": datetime.now(UTC)},
        {"expires_at": datetime.now(UTC) - timedelta(seconds=1)},
    ],
)
def test_skips_an_invitation_that_is_no_longer_pending(
    db: Session, outbox: MemoryEmailBackend, change: dict[str, Any]
) -> None:
    invitation = InvitationFactory.create(**change)
    assert send_organisation_email.delay("invitation", str(invitation.id)).get() == SKIPPED
    assert outbox.outbox == []


def test_skips_team_emails_for_an_archived_organisation(
    db: Session, outbox: MemoryEmailBackend
) -> None:
    org = OrganisationFactory.create(status=OrganisationStatus.ARCHIVED)
    invitation = InvitationFactory.create(organisation=org)
    grant = ConsultantGrantFactory.create(organisation=org)
    assert send_organisation_email.delay("invitation", str(invitation.id)).get() == SKIPPED
    assert send_organisation_email.delay("consultant_access", str(grant.id)).get() == SKIPPED
    assert outbox.outbox == []


def test_sends_consultant_access_only_while_waiting(
    db: Session, outbox: MemoryEmailBackend
) -> None:
    grant = ConsultantGrantFactory.create(consultant_email="amy.acme@innovaluation.enterprises")
    assert send_organisation_email.delay("consultant_access", str(grant.id)).get() == SENT
    assert outbox.outbox[0].to == "amy.acme@innovaluation.enterprises"
    grant.revoked_at = datetime.now(UTC)
    db.flush()
    assert send_organisation_email.delay("consultant_access", str(grant.id)).get() == SKIPPED


def test_skips_an_unknown_team_row(db: Session, outbox: MemoryEmailBackend) -> None:
    for kind in ("invitation", "consultant_access"):
        assert send_organisation_email.delay(kind, str(uuid.uuid4())).get() == SKIPPED
    assert outbox.outbox == []
