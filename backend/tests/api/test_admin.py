"""The admin panel (P8.08): platform staff only, every change in the audit trail, and no
client results, answers or idea text in anything it returns."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from kombu.exceptions import OperationalError as BrokerError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import platform_admins
from app.api.v1 import admin as admin_routes
from app.core.security import hash_token, invitation_token_value
from app.emails.backends import MemoryEmailBackend
from app.jobs.tasks import emails as email_tasks
from app.models import AuditEvent, Membership, Report, User
from app.models.enums import (
    AdviceSubject,
    AiRunStatus,
    AiTouchpoint,
    MembershipRole,
    OrganisationStatus,
    ReportStatus,
)
from app.services import admin
from app.services.audit import AuditAction, record
from tests.api.flows import as_user
from tests.api.helpers import csrf, member, signed_in
from tests.factories import (
    AiRunFactory,
    ConsultantGrantFactory,
    IdeaFactory,
    InvitationFactory,
    OrganisationFactory,
    UserFactory,
    verified_user,
)

ADMIN = "/api/v1/admin"
# Text a client wrote. It must never appear in anything the admin panel returns.
CLIENT_TEXT = "ZZCLIENT-secret-idea-text"


@pytest.fixture(autouse=True)
def _no_redis_or_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests have neither; the checks themselves are tested below with stand-ins."""
    monkeypatch.setattr(
        admin,
        "SERVICE_CHECKS",
        [lambda: admin.Check("Queue (Redis)", ok=True, detail="Reachable.")],
    )


def _admin(client: TestClient, **kwargs: object) -> User:
    user = verified_user(is_platform_admin=True, **kwargs)
    client.cookies.clear()
    signed_in(client, user)
    return user


def _get_routes() -> list[str]:
    return [
        route.path.removeprefix("/admin")
        for route in admin_routes.router.routes
        if isinstance(route, APIRoute)
        and "GET" in (route.methods or set())
        and "{" not in route.path
    ]


def _post_routes(user_id: uuid.UUID, org_id: uuid.UUID) -> list[str]:
    paths = [
        route.path.removeprefix("/admin")
        for route in admin_routes.router.routes
        if isinstance(route, APIRoute) and "POST" in (route.methods or set())
    ]
    return [p.format(user_id=user_id, organisation_id=org_id) for p in paths]


# Who may use it


def test_only_platform_admins_reach_the_admin_panel(client: TestClient) -> None:
    owner, org = member(MembershipRole.OWNER)
    other = verified_user()
    as_user(client, owner, org)
    gets = _get_routes()
    posts = _post_routes(other.id, org.id)
    assert len(gets) >= 6
    assert len(posts) >= 5
    for path in gets:
        assert client.get(f"{ADMIN}{path}").status_code == 404, path
    for path in posts:
        assert client.post(f"{ADMIN}{path}", headers=csrf(client)).status_code == 404, path
    client.cookies.clear()
    assert client.get(f"{ADMIN}/overview").status_code == 401


def test_me_says_who_is_platform_staff(client: TestClient) -> None:
    _admin(client)
    assert client.get("/api/v1/me").json()["is_platform_admin"] is True
    owner, org = member(MembershipRole.OWNER)
    as_user(client, owner, org)
    assert client.get("/api/v1/me").json()["is_platform_admin"] is False


def test_an_admin_gets_no_access_to_an_organisation(client: TestClient) -> None:
    """Being platform staff opens no organisation: results stay the client's."""
    org = OrganisationFactory.create()
    _admin(client)
    chosen = client.post(
        "/api/v1/me/active-organisation",
        json={"organisation_id": str(org.id)},
        headers=csrf(client),
    )
    assert chosen.status_code == 404


def test_nothing_the_panel_returns_holds_client_text(client: TestClient, db: Session) -> None:
    owner, org = member(MembershipRole.OWNER, name="Owner")
    IdeaFactory.create(organisation=org, title=CLIENT_TEXT, summary=CLIENT_TEXT)
    AiRunFactory.create(organisation=org, user_prompt=CLIENT_TEXT, requested_by_user_id=owner.id)
    record(
        db,
        AuditAction.IDEA_CREATED,
        actor=owner,
        organisation_id=org.id,
        target_type="idea",
        target_id=uuid.uuid4(),
        details={"title": CLIENT_TEXT},
    )
    db.flush()
    _admin(client)
    for path in _get_routes():
        body = client.get(f"{ADMIN}{path}").text
        assert CLIENT_TEXT not in body, path
    detail = client.get(f"{ADMIN}/users/{owner.id}").text
    assert CLIENT_TEXT not in detail


# Accounts


def test_accounts_are_listed_newest_first_and_searched(client: TestClient) -> None:
    older = verified_user(name="Ada Lovelace", email="ada.acme@innovaluation.enterprises")
    older.created_at = datetime.now(UTC) - timedelta(days=2)
    verified_user(name="Percent 100%", email="pc.acme@innovaluation.enterprises")
    _admin(client, name="Admin")

    everyone = client.get(f"{ADMIN}/users").json()
    assert everyone["total"] == 3
    assert everyone["users"][-1]["email"] == "ada.acme@innovaluation.enterprises"

    found = client.get(f"{ADMIN}/users", params={"q": "LOVELACE"}).json()
    assert [u["email"] for u in found["users"]] == ["ada.acme@innovaluation.enterprises"]
    # % matches itself, not everything.
    percent = client.get(f"{ADMIN}/users", params={"q": "%"}).json()
    assert [u["email"] for u in percent["users"]] == ["pc.acme@innovaluation.enterprises"]

    paged = client.get(f"{ADMIN}/users", params={"page": 2, "page_size": 2}).json()
    assert (paged["total"], paged["page"], len(paged["users"])) == (3, 2, 1)
    assert client.get(f"{ADMIN}/users", params={"page_size": 101}).status_code == 422


def test_an_account_shows_its_organisations(client: TestClient) -> None:
    person, org = member(MembershipRole.ADMIN)
    _admin(client)
    detail = client.get(f"{ADMIN}/users/{person.id}").json()
    assert detail["organisations"] == 1
    assert detail["memberships"] == [
        {
            "organisation_id": str(org.id),
            "organisation_name": org.name,
            "organisation_status": "active",
            "role": "admin",
        }
    ]
    assert client.get(f"{ADMIN}/users/{uuid.uuid4()}").status_code == 404


def test_disabling_an_account_ends_its_sessions_at_once(client: TestClient, db: Session) -> None:
    person, org = member(MembershipRole.MEMBER)
    as_user(client, person, org)
    their_cookies = dict(client.cookies)
    me = _admin(client)
    admin_cookies = dict(client.cookies)

    disabled = client.post(f"{ADMIN}/users/{person.id}/disable", headers=csrf(client))
    assert disabled.status_code == 200
    assert disabled.json()["active"] is False

    client.cookies.clear()
    for name, value in their_cookies.items():
        client.cookies.set(name, value)
    assert client.get("/api/v1/me").status_code == 401

    client.cookies.clear()
    for name, value in admin_cookies.items():
        client.cookies.set(name, value)
    enabled = client.post(f"{ADMIN}/users/{person.id}/enable", headers=csrf(client))
    assert enabled.json()["active"] is True

    # The old session stays ended; signing in again works.
    client.cookies.clear()
    for name, value in their_cookies.items():
        client.cookies.set(name, value)
    assert client.get("/api/v1/me").status_code == 401
    as_user(client, person, org)
    assert client.get("/api/v1/me").status_code == 200

    events = db.scalars(
        select(AuditEvent)
        .where(
            AuditEvent.target_id == person.id,
            AuditEvent.action.in_([AuditAction.USER_DISABLED, AuditAction.USER_ENABLED]),
        )
        .order_by(AuditEvent.created_at)
    ).all()
    assert [(e.action, e.actor_user_id) for e in events] == [
        (AuditAction.USER_DISABLED, me.id),
        (AuditAction.USER_ENABLED, me.id),
    ]


def test_an_admin_cannot_disable_their_own_account(client: TestClient) -> None:
    me = _admin(client)
    refused = client.post(f"{ADMIN}/users/{me.id}/disable", headers=csrf(client))
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "own_account"


def test_disabling_twice_records_it_once(client: TestClient, db: Session) -> None:
    person = verified_user()
    _admin(client)
    for _ in range(2):
        assert client.post(f"{ADMIN}/users/{person.id}/disable", headers=csrf(client)).is_success
    count = db.scalars(
        select(AuditEvent).where(
            AuditEvent.target_id == person.id, AuditEvent.action == AuditAction.USER_DISABLED
        )
    ).all()
    assert len(count) == 1


# Organisations


def test_organisations_are_listed_with_counts_only(client: TestClient) -> None:
    _, org = member(MembershipRole.OWNER)
    member(MembershipRole.MEMBER, org)
    IdeaFactory.create(organisation=org)
    OrganisationFactory.create(name="Quiet Ltd", status=OrganisationStatus.ARCHIVED)
    _admin(client)

    listed = client.get(f"{ADMIN}/organisations").json()
    assert listed["total"] == 2
    row = next(o for o in listed["organisations"] if o["id"] == str(org.id))
    assert (row["members"], row["readiness_results"], row["ideas"]) == (2, 0, 1)
    archived = client.get(f"{ADMIN}/organisations", params={"status": "archived"}).json()
    assert [o["name"] for o in archived["organisations"]] == ["Quiet Ltd"]


def test_archiving_makes_an_organisation_view_only_and_tells_its_owners(
    client: TestClient,
) -> None:
    owner, org = member(MembershipRole.OWNER)
    _admin(client)
    archived = client.post(f"{ADMIN}/organisations/{org.id}/archive", headers=csrf(client))
    assert archived.status_code == 200
    assert archived.json()["status"] == "archived"

    client.cookies.clear()
    signed_in(client, owner)
    # Archived: it cannot be the active organisation any more.
    chosen = client.post(
        "/api/v1/me/active-organisation",
        json={"organisation_id": str(org.id)},
        headers=csrf(client),
    )
    assert chosen.status_code == 409
    assert chosen.json()["error"]["code"] == "organisation_archived"

    _admin(client)
    restored = client.post(f"{ADMIN}/organisations/{org.id}/restore", headers=csrf(client))
    assert restored.json()["status"] == "active"

    as_user(client, owner, org)
    labels = [e["action_label"] for e in client.get("/api/v1/audit").json()["events"]]
    assert labels[:2] == [
        "Organisation restored by the platform team",
        "Organisation archived by the platform team",
    ]
    _admin(client)
    unknown = client.post(f"{ADMIN}/organisations/{uuid.uuid4()}/archive", headers=csrf(client))
    assert unknown.status_code == 404


# How the platform runs


def test_the_overview_shows_services_size_and_method(client: TestClient) -> None:
    member(MembershipRole.OWNER)
    AiRunFactory.create(cost_micro_usd=1_234_567)
    _admin(client)

    overview = client.get(f"{ADMIN}/overview").json()
    checks = {c["name"]: c["ok"] for c in overview["checks"]}
    assert checks["Database"] is True
    assert checks["Queue (Redis)"] is True
    assert {"Email", "AI"} <= set(checks)
    totals = overview["totals"]
    assert totals["users"] == 2
    assert totals["platform_admins"] == 1
    assert totals["ai_runs_last_day"] == 1
    assert totals["ai_cost_usd_last_30_days"] == "1.2346"
    method = overview["method"]
    assert method["question_sets"] == [
        {"version": 1, "dimensions": 12, "questions": 60, "current": True}
    ]
    assert len(method["touchpoints"]) == 6
    assert method["report_template_version"] >= 1


def test_a_service_that_does_not_answer_is_shown_as_down(monkeypatch: pytest.MonkeyPatch) -> None:
    class NoBroker:
        def ping(self, timeout: float) -> list[object]:
            raise ConnectionError(timeout)

    monkeypatch.setattr("app.jobs.celery_app.celery_app.control", NoBroker())
    worker = admin._worker_check()
    assert (worker.ok, worker.detail) == (False, "No worker answered.")

    class Settings:
        redis_url = "redis://127.0.0.1:1/0"  # nothing listens on port 1

    monkeypatch.setattr(admin, "get_settings", Settings)
    assert admin._redis_check().ok is False


def test_ai_usage_is_counted_per_day_kind_and_organisation(client: TestClient) -> None:
    big = OrganisationFactory.create(name="Big spender")
    small = OrganisationFactory.create(name="Small spender")
    AiRunFactory.create(
        organisation=big,
        touchpoint=AiTouchpoint.PROPOSE_IQ_SCORES,
        cost_micro_usd=3_000_000,
        input_tokens=1000,
        output_tokens=500,
        status=AiRunStatus.SUCCEEDED,
    )
    AiRunFactory.create(organisation=small, cost_micro_usd=500_000, status=AiRunStatus.FAILED)
    old = AiRunFactory.create(organisation=small, cost_micro_usd=9_000_000)
    old.created_at = datetime.now(UTC) - timedelta(days=40)
    _admin(client)

    usage = client.get(f"{ADMIN}/ai-usage").json()
    assert usage["days"] == 30
    assert (usage["total"]["runs"], usage["total"]["failed"]) == (2, 1)
    assert usage["total"]["cost_usd"] == "3.5000"
    assert len(usage["by_day"]) == 30
    assert usage["by_day"][0]["runs"] == 2  # today first
    assert [t["key"] for t in usage["by_touchpoint"]] == ["propose_iq_scores", "explain_question"]
    assert [o["label"] for o in usage["top_organisations"]] == ["Big spender", "Small spender"]
    # The platform-wide daily cap, and what the last 24 hours spent against it.
    assert usage["spent_last_24_hours_usd"] == "3.5000"
    assert usage["daily_spend_limit_usd"] == "100.00"
    longer = client.get(f"{ADMIN}/ai-usage", params={"days": 60}).json()
    assert longer["total"]["runs"] == 3
    assert client.get(f"{ADMIN}/ai-usage", params={"days": 0}).status_code == 422


def test_failed_reports_are_listed_with_their_reason(client: TestClient, db: Session) -> None:
    org = OrganisationFactory.create(name="Reports Ltd")
    failed = Report(
        organisation_id=org.id,
        subject_type=AdviceSubject.READINESS_RESULT,
        subject_id=uuid.uuid4(),
        question_set_version=1,
        version=1,
        status=ReportStatus.FAILED,
        template_version=1,
        snapshot={"secret": CLIENT_TEXT},
        error="The report was not drawn in time.",
    )
    db.add(failed)
    db.flush()
    _admin(client)
    checks = client.get(f"{ADMIN}/reports")
    assert CLIENT_TEXT not in checks.text
    body = checks.json()
    assert (body["failed"], body["ready"]) == (1, 0)
    assert body["failures"][0]["organisation_name"] == "Reports Ltd"
    assert body["failures"][0]["error"] == "The report was not drawn in time."


def test_a_test_email_goes_to_the_admin_only_and_is_limited(
    client: TestClient, outbox: MemoryEmailBackend
) -> None:
    _admin(client, email="staff.acme@innovaluation.enterprises")
    for _ in range(admin.TEST_EMAILS_PER_HOUR):
        assert client.post(f"{ADMIN}/test-email", headers=csrf(client)).status_code == 202
    assert [m.to for m in outbox.outbox] == [
        "staff.acme@innovaluation.enterprises"
    ] * admin.TEST_EMAILS_PER_HOUR
    assert "test email" in outbox.outbox[0].text
    refused = client.post(f"{ADMIN}/test-email", headers=csrf(client))
    assert refused.status_code == 429


def test_a_test_email_the_queue_cannot_take_is_not_on_record(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broker_down(*args: object) -> None:
        raise BrokerError("connection refused")

    monkeypatch.setattr(email_tasks.send_test_email, "delay", broker_down)
    _admin(client, email="staff.acme@innovaluation.enterprises")
    response = client.post(f"{ADMIN}/test-email", headers=csrf(client))
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "queue_unavailable"
    sent = select(AuditEvent).where(AuditEvent.action == AuditAction.TEST_EMAIL_SENT.value)
    assert db.scalars(sent).all() == []


# The platform's own trail


def test_the_trail_holds_account_and_admin_events_but_no_client_work(
    client: TestClient, db: Session
) -> None:
    owner, org = member(
        MembershipRole.OWNER, name="Owner", email="owner.acme@innovaluation.enterprises"
    )
    record(db, AuditAction.IDEA_CREATED, actor=owner, organisation_id=org.id)
    _admin(client, name="Staff", email="staff.acme@innovaluation.enterprises")
    client.post(f"{ADMIN}/organisations/{org.id}/archive", headers=csrf(client))

    events = client.get(f"{ADMIN}/audit").json()["events"]
    actions = [e["action"] for e in events]
    assert "idea.created" not in actions
    archived = next(e for e in events if e["action"] == "organisation.archived")
    assert archived["actor"] == "Staff (staff.acme@innovaluation.enterprises)"
    assert archived["subject"] == org.name
    assert archived["action_label"] == "Organisation archived by the platform team"
    assert "user.signed_in" in actions

    only = client.get(f"{ADMIN}/audit", params={"action": "user.signed_in"}).json()["events"]
    assert {e["action"] for e in only} == {"user.signed_in"}
    kinds = {a["action"] for a in client.get(f"{ADMIN}/audit/actions").json()}
    assert "idea.created" not in kinds
    assert "organisation.archived" in kinds


def test_the_trail_is_paged(client: TestClient, db: Session) -> None:
    _admin(client)
    for _ in range(3):
        record(db, AuditAction.SIGN_IN_FAILED, actor=None)
    db.flush()
    first = client.get(f"{ADMIN}/audit", params={"limit": 2}).json()
    assert len(first["events"]) == 2
    assert first["next_before"]
    rest = client.get(
        f"{ADMIN}/audit", params={"limit": 200, "before": first["next_before"]}
    ).json()
    seen = [e["id"] for e in first["events"]] + [e["id"] for e in rest["events"]]
    assert len(seen) == len(set(seen)) >= 4
    assert rest["next_before"] is None


# Platform staff belong to no organisation


def test_a_platform_admin_cannot_create_an_organisation(client: TestClient, db: Session) -> None:
    staff = _admin(client)
    response = client.post(
        "/api/v1/organisations", json={"name": "Acme", "currency": "GBP"}, headers=csrf(client)
    )
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "platform_admin_has_no_organisation"
    assert not _belongs(db, staff)


def test_a_platform_admin_cannot_accept_an_invitation(client: TestClient, db: Session) -> None:
    staff = _admin(client)
    owner, org = member(MembershipRole.OWNER)
    invitation = InvitationFactory.create(
        organisation=org, email=staff.email, invited_by_user_id=owner.id
    )
    invitation.token_hash = hash_token(invitation_token_value(invitation.id))
    db.flush()
    response = client.post(
        "/api/v1/invitations/accept",
        json={"token": invitation_token_value(invitation.id)},
        headers=csrf(client),
    )
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "platform_admin_has_no_organisation"
    assert invitation.accepted_at is None
    assert not _belongs(db, staff)


def test_a_platform_admin_cannot_accept_consultant_access(client: TestClient, db: Session) -> None:
    staff = _admin(client)
    owner, org = member(MembershipRole.OWNER)
    grant = ConsultantGrantFactory.create(
        organisation=org, consultant_email=staff.email, granted_by_user_id=owner.id
    )
    response = client.post(f"/api/v1/me/consultant-access/{grant.id}/accept", headers=csrf(client))
    assert response.status_code == 403, response.text
    assert response.json()["error"]["code"] == "platform_admin_has_no_organisation"
    assert grant.accepted_at is None


def test_the_command_refuses_an_account_with_an_organisation(
    db: Session, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(platform_admins, "SessionLocal", lambda: _Borrowed(db))
    owner, _ = member(MembershipRole.OWNER)
    consultant = verified_user()
    grant = ConsultantGrantFactory.create(
        consultant_email=consultant.email,
        consultant_user_id=consultant.id,
        accepted_at=datetime.now(UTC),
    )
    for person in (owner, consultant):
        assert platform_admins.main(["grant", person.email]) == 1
        assert "belongs to an organisation" in capsys.readouterr().out
        assert person.is_platform_admin is False

    # Access that has ended does not count.
    grant.revoked_at = datetime.now(UTC)
    db.flush()
    assert platform_admins.main(["grant", consultant.email]) == 0
    assert consultant.is_platform_admin is True


def _belongs(db: Session, user: User) -> bool:
    return db.scalar(select(Membership.id).where(Membership.user_id == user.id)) is not None


# The command that makes platform admins


def test_the_command_grants_and_revokes(
    db: Session, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    person = verified_user(email="new.staff.acme@innovaluation.enterprises")
    unverified = UserFactory.create(email="unconfirmed.acme@innovaluation.enterprises")
    db.flush()
    monkeypatch.setattr(platform_admins, "SessionLocal", lambda: _Borrowed(db))

    assert platform_admins.main(["grant", "New.Staff.acme@innovaluation.enterprises"]) == 0
    assert person.is_platform_admin is True
    assert platform_admins.main(["grant", "new.staff.acme@innovaluation.enterprises"]) == 0
    assert "Nothing to change" in capsys.readouterr().out.splitlines()[-1]
    assert platform_admins.main(["revoke", "new.staff.acme@innovaluation.enterprises"]) == 0
    assert person.is_platform_admin is False
    assert platform_admins.main(["grant", "nobody.acme@innovaluation.enterprises"]) == 1
    assert platform_admins.main(["grant", unverified.email]) == 1

    actions = db.scalars(
        select(AuditEvent.action)
        .where(AuditEvent.target_id == person.id, AuditEvent.action.like("admin.%"))
        .order_by(AuditEvent.created_at)
    ).all()
    assert actions == [AuditAction.PLATFORM_ADMIN_GRANTED, AuditAction.PLATFORM_ADMIN_REVOKED]


class _Borrowed:
    """The test's session, used as ``with SessionLocal() as db`` without closing it."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def __enter__(self) -> Session:
        return self.db

    def __exit__(self, *_: object) -> None:
        return None
