"""Invitations: invite by email, list, revoke, preview and accept."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_token, invitation_token_value
from app.emails.backends import MemoryEmailBackend
from app.models import AuditEvent, Invitation, Membership, Organisation, User
from app.models.enums import MembershipRole, OrganisationStatus
from app.services import invitations as invitation_service
from app.services.audit import AuditAction
from tests.api.helpers import csrf, member, signed_in, token_from
from tests.factories import (
    ConsultantGrantFactory,
    InvitationFactory,
    MembershipFactory,
    verified_user,
)

INVITATIONS = "/api/v1/organisation/invitations"
PREVIEW = "/api/v1/invitations/preview"
ACCEPT = "/api/v1/invitations/accept"
ORG = "/api/v1/organisation"


def _invite(client: TestClient, email: str, role: str = "member") -> Any:
    return client.post(INVITATIONS, json={"email": email, "role": role}, headers=csrf(client))


def _accept(client: TestClient, token: str) -> Any:
    return client.post(ACCEPT, json={"token": token}, headers=csrf(client))


def _membership(db: Session, org: Organisation, user: User) -> Membership | None:
    return db.scalar(
        select(Membership).where(
            Membership.organisation_id == org.id, Membership.user_id == user.id
        )
    )


def _invited(
    client: TestClient, outbox: MemoryEmailBackend, email: str, role: str = "member"
) -> str:
    """Invite ``email`` as the signed-in admin; returns the token from the email."""
    response = _invite(client, email, role)
    assert response.status_code == 201, response.text
    return token_from(outbox.outbox[-1])


# Inviting


def test_invite_sends_an_email_with_a_single_use_link(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    admin, org = member(MembershipRole.ADMIN, name="Ada Admin")
    signed_in(client, admin)
    response = _invite(client, "  New.Person.acme@Innovaluation.enterprises ", "committee")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["email"] == "new.person.acme@innovaluation.enterprises"
    assert body["role"] == "committee"
    assert body["invited_by_name"] == "Ada Admin"
    assert body["expired"] is False

    [message] = outbox.outbox
    assert message.to == "new.person.acme@innovaluation.enterprises"
    assert org.name in message.text
    assert "Ada Admin" in message.text
    assert "a committee member" in message.text
    assert "7 days" in message.text
    assert "/invitations/accept#token=" in message.link

    invitation = db.get(Invitation, body["id"])
    assert invitation is not None
    token = token_from(message)
    assert invitation.token_hash == hash_token(token)
    assert token not in invitation.token_hash
    [event] = db.scalars(
        select(AuditEvent).where(AuditEvent.action == AuditAction.MEMBER_INVITED.value)
    ).all()
    assert event.details == {"role": "committee"}
    assert event.organisation_id == org.id


def test_inviting_again_replaces_the_old_link(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    admin, org = member(MembershipRole.ADMIN)
    signed_in(client, admin)
    old = _invited(client, outbox, "again.acme@innovaluation.enterprises")
    new = _invited(client, outbox, "again.acme@innovaluation.enterprises", "investor")
    assert old != new
    rows = client.get(INVITATIONS).json()
    assert [(r["email"], r["role"]) for r in rows] == [
        ("again.acme@innovaluation.enterprises", "investor")
    ]

    person = verified_user(email="again.acme@innovaluation.enterprises")
    signed_in(client, person)
    assert _accept(client, old).json()["error"]["code"] == "invalid_invitation"
    assert _accept(client, new).status_code == 200
    found = _membership(db, org, person)
    assert found is not None
    assert found.role is MembershipRole.INVESTOR


def test_only_an_owner_invites_an_owner(client: TestClient, outbox: MemoryEmailBackend) -> None:
    owner, org = member(MembershipRole.OWNER)
    admin, _ = member(MembershipRole.ADMIN, org)
    signed_in(client, admin)
    response = _invite(client, "boss.acme@innovaluation.enterprises", "owner")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "owner_only"
    assert outbox.outbox == []
    signed_in(client, owner)
    assert _invite(client, "boss.acme@innovaluation.enterprises", "owner").status_code == 201


def test_cannot_invite_an_existing_member(client: TestClient, outbox: MemoryEmailBackend) -> None:
    admin, org = member(MembershipRole.ADMIN)
    existing, _ = member(MembershipRole.MEMBER, org)
    signed_in(client, admin)
    response = _invite(client, existing.email.upper())
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "already_member"
    assert outbox.outbox == []


@pytest.mark.parametrize(
    "body",
    [
        {"email": "not-an-email", "role": "member"},
        {"email": "a.acme@innovaluation.enterprises", "role": "consultant"},
        {"email": "a.acme@innovaluation.enterprises"},
        {"email": "a.acme@innovaluation.enterprises", "role": "member", "organisation_id": "x"},
    ],
)
def test_invite_rejects_bad_input(client: TestClient, body: dict[str, Any]) -> None:
    admin, _ = member(MembershipRole.ADMIN)
    signed_in(client, admin)
    assert client.post(INVITATIONS, json=body, headers=csrf(client)).status_code == 422


@pytest.mark.parametrize("role", [MembershipRole.MEMBER, MembershipRole.INVESTOR])
def test_non_managers_cannot_invite_or_see_invitations(
    client: TestClient, role: MembershipRole
) -> None:
    user, _ = member(role)
    signed_in(client, user)
    assert _invite(client, "x.acme@innovaluation.enterprises").status_code == 403
    assert client.get(INVITATIONS).status_code == 403


def test_a_consultant_cannot_see_or_send_invitations(
    client: TestClient, outbox: MemoryEmailBackend
) -> None:
    _, org = member(MembershipRole.ADMIN)
    consultant = verified_user()
    ConsultantGrantFactory.create(
        organisation=org,
        consultant_email=consultant.email,
        consultant_user_id=consultant.id,
        accepted_at=datetime.now(UTC),
    )
    signed_in(client, consultant, org)
    assert client.get(ORG).json()["role"] == "consultant"
    for response in (client.get(INVITATIONS), _invite(client, "x.acme@innovaluation.enterprises")):
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "forbidden"
    assert outbox.outbox == []


def test_invitations_are_limited_per_organisation(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(invitation_service, "INVITE_LIMIT", 2)
    admin, _ = member(MembershipRole.ADMIN)
    signed_in(client, admin)
    assert _invite(client, "a.acme@innovaluation.enterprises").status_code == 201
    assert _invite(client, "b.acme@innovaluation.enterprises").status_code == 201
    assert (
        _invite(client, "c.acme@innovaluation.enterprises").json()["error"]["code"]
        == "too_many_requests"
    )


def test_archived_organisation_cannot_invite(client: TestClient, db: Session) -> None:
    admin, org = member(MembershipRole.ADMIN)
    signed_in(client, admin)
    org.status = OrganisationStatus.ARCHIVED
    db.flush()
    assert (
        _invite(client, "a.acme@innovaluation.enterprises").json()["error"]["code"]
        == "organisation_archived"
    )


# Listing and revoking


def test_list_shows_pending_and_expired_but_not_used_ones(client: TestClient) -> None:
    admin, org = member(MembershipRole.ADMIN)
    InvitationFactory.create(organisation=org, email="pending.acme@innovaluation.enterprises")
    InvitationFactory.create(
        organisation=org,
        email="expired.acme@innovaluation.enterprises",
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    InvitationFactory.create(
        organisation=org,
        email="accepted.acme@innovaluation.enterprises",
        accepted_at=datetime.now(UTC),
    )
    InvitationFactory.create(
        organisation=org,
        email="revoked.acme@innovaluation.enterprises",
        revoked_at=datetime.now(UTC),
    )
    InvitationFactory.create(email="other-org.globex@innovaluation.enterprises")
    signed_in(client, admin)
    rows = {r["email"]: r for r in client.get(INVITATIONS).json()}
    assert set(rows) == {
        "pending.acme@innovaluation.enterprises",
        "expired.acme@innovaluation.enterprises",
    }
    assert rows["expired.acme@innovaluation.enterprises"]["expired"] is True
    assert rows["pending.acme@innovaluation.enterprises"]["expired"] is False


def test_revoke_stops_the_link(client: TestClient, db: Session, outbox: MemoryEmailBackend) -> None:
    admin, org = member(MembershipRole.ADMIN)
    signed_in(client, admin)
    token = _invited(client, outbox, "gone.acme@innovaluation.enterprises")
    [row] = client.get(INVITATIONS).json()
    response = client.delete(f"{INVITATIONS}/{row['id']}", headers=csrf(client))
    assert response.status_code == 200
    assert client.get(INVITATIONS).json() == []
    assert client.delete(f"{INVITATIONS}/{row['id']}", headers=csrf(client)).status_code == 404
    assert client.post(PREVIEW, json={"token": token}).status_code == 400

    person = verified_user(email="gone.acme@innovaluation.enterprises")
    signed_in(client, person)
    assert _accept(client, token).json()["error"]["code"] == "invalid_invitation"
    assert _membership(db, org, person) is None


def test_invitations_of_another_organisation_are_not_found(client: TestClient, db: Session) -> None:
    admin, _ = member(MembershipRole.ADMIN)
    other = InvitationFactory.create(email="theirs.acme@innovaluation.enterprises")
    signed_in(client, admin)
    assert "theirs.acme@innovaluation.enterprises" not in client.get(INVITATIONS).text
    response = client.delete(f"{INVITATIONS}/{other.id}", headers=csrf(client))
    assert response.status_code == 404
    db.refresh(other)
    assert other.revoked_at is None


# Preview and accept


def test_preview_needs_only_the_token(client: TestClient, outbox: MemoryEmailBackend) -> None:
    admin, org = member(MembershipRole.ADMIN)
    signed_in(client, admin)
    token = _invited(client, outbox, "guest.acme@innovaluation.enterprises", "investor")
    client.cookies.clear()
    response = client.post(PREVIEW, json={"token": token})
    assert response.status_code == 200
    body = response.json()
    assert body["organisation_name"] == org.name
    assert body["email"] == "guest.acme@innovaluation.enterprises"
    assert body["role"] == "investor"


@pytest.mark.parametrize("token", ["not-a-token", "x" * 200])
def test_preview_of_an_unknown_token(client: TestClient, token: str) -> None:
    response = client.post(PREVIEW, json={"token": token})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_invitation"


def test_accept_joins_and_switches_to_the_organisation(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    admin, org = member(MembershipRole.ADMIN)
    signed_in(client, admin)
    token = _invited(client, outbox, "joiner.acme@innovaluation.enterprises", "committee")

    joiner = verified_user(email="joiner.acme@innovaluation.enterprises")
    signed_in(client, joiner)
    response = _accept(client, token)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["active_organisation_id"] == str(org.id)
    assert [m["role"] for m in body["memberships"]] == ["committee"]
    assert client.get(ORG).json()["role"] == "committee"

    invitation = db.scalar(
        select(Invitation).where(Invitation.email == "joiner.acme@innovaluation.enterprises")
    )
    assert invitation is not None
    assert invitation.accepted_at is not None
    [event] = db.scalars(
        select(AuditEvent).where(AuditEvent.action == AuditAction.INVITATION_ACCEPTED.value)
    ).all()
    assert event.actor_user_id == joiner.id
    assert event.details == {"role": "committee", "already_member": False}
    # Used once: a second click does nothing.
    assert _accept(client, token).json()["error"]["code"] == "invalid_invitation"


def test_accept_needs_the_invited_email(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    admin, org = member(MembershipRole.ADMIN)
    signed_in(client, admin)
    token = _invited(client, outbox, "right.acme@innovaluation.enterprises")
    wrong = verified_user(email="wrong.acme@innovaluation.enterprises")
    signed_in(client, wrong)
    response = _accept(client, token)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "invitation_email_mismatch"
    assert _membership(db, org, wrong) is None
    # The link still works for the right person.
    signed_in(client, verified_user(email="right.acme@innovaluation.enterprises"))
    assert _accept(client, token).status_code == 200


def test_accept_needs_a_session_and_csrf(client: TestClient, outbox: MemoryEmailBackend) -> None:
    admin, _ = member(MembershipRole.ADMIN)
    signed_in(client, admin)
    token = _invited(client, outbox, "csrf.acme@innovaluation.enterprises")
    client.cookies.clear()
    assert client.post(ACCEPT, json={"token": token}).status_code == 401
    signed_in(client, verified_user(email="csrf.acme@innovaluation.enterprises"))
    response = client.post(ACCEPT, json={"token": token})
    assert response.json()["error"]["code"] == "csrf_failed"


def test_accept_an_expired_invitation(client: TestClient, db: Session) -> None:
    _, org = member(MembershipRole.ADMIN)
    invitation = InvitationFactory.create(
        organisation=org,
        email="late.acme@innovaluation.enterprises",
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    invitation.token_hash = hash_token(invitation_token_value(invitation.id))
    db.flush()
    person = verified_user(email="late.acme@innovaluation.enterprises")
    signed_in(client, person)
    assert (
        _accept(client, invitation_token_value(invitation.id)).json()["error"]["code"]
        == "invalid_invitation"
    )
    assert _membership(db, org, person) is None


def test_accept_into_an_archived_organisation(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    admin, org = member(MembershipRole.ADMIN)
    signed_in(client, admin)
    token = _invited(client, outbox, "arch.acme@innovaluation.enterprises")
    org.status = OrganisationStatus.ARCHIVED
    db.flush()
    signed_in(client, verified_user(email="arch.acme@innovaluation.enterprises"))
    assert _accept(client, token).json()["error"]["code"] == "invalid_invitation"


def test_an_existing_member_keeps_their_role(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    owner, org = member(MembershipRole.OWNER)
    signed_in(client, owner)
    token = _invited(client, outbox, "later.acme@innovaluation.enterprises", "investor")
    person = verified_user(email="later.acme@innovaluation.enterprises")
    db.add(Membership(organisation_id=org.id, user_id=person.id, role=MembershipRole.ADMIN))
    db.flush()
    signed_in(client, person)
    assert _accept(client, token).status_code == 200
    found = _membership(db, org, person)
    assert found is not None
    assert found.role is MembershipRole.ADMIN


# Review fixes


def test_cancel_after_accept_is_not_found(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    admin, _ = member(MembershipRole.ADMIN)
    signed_in(client, admin)
    token = _invited(client, outbox, "quick.acme@innovaluation.enterprises")
    [row] = client.get(INVITATIONS).json()
    person = verified_user(email="quick.acme@innovaluation.enterprises")
    signed_in(client, person)
    assert _accept(client, token).status_code == 200
    signed_in(client, admin)
    assert client.delete(f"{INVITATIONS}/{row['id']}", headers=csrf(client)).status_code == 404
    invitation = db.get(Invitation, row["id"])
    assert invitation is not None
    assert invitation.revoked_at is None


def test_invitation_from_a_removed_admin_is_refused(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    admin, org = member(MembershipRole.ADMIN)
    signed_in(client, admin)
    token = _invited(client, outbox, "late-joiner.acme@innovaluation.enterprises")
    found = _membership(db, org, admin)
    assert found is not None
    db.delete(found)
    db.flush()
    person = verified_user(email="late-joiner.acme@innovaluation.enterprises")
    signed_in(client, person)
    assert _accept(client, token).json()["error"]["code"] == "invalid_invitation"
    assert _membership(db, org, person) is None


def test_owner_invitation_needs_the_sender_to_still_be_an_owner(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    owner, org = member(MembershipRole.OWNER)
    member(MembershipRole.OWNER, org)
    signed_in(client, owner)
    token = _invited(client, outbox, "heir.acme@innovaluation.enterprises", "owner")
    sender = _membership(db, org, owner)
    assert sender is not None
    sender.role = MembershipRole.ADMIN
    db.flush()
    heir = verified_user(email="heir.acme@innovaluation.enterprises")
    signed_in(client, heir)
    assert _accept(client, token).json()["error"]["code"] == "invalid_invitation"
    assert _membership(db, org, heir) is None


def test_joining_ends_consultant_access(
    client: TestClient, db: Session, outbox: MemoryEmailBackend
) -> None:
    admin, org = member(MembershipRole.ADMIN)
    amy = verified_user(email="amy-joins.acme@innovaluation.enterprises")
    grant = ConsultantGrantFactory.create(
        organisation=org,
        consultant_email=amy.email,
        consultant_user_id=amy.id,
        accepted_at=datetime.now(UTC),
    )
    signed_in(client, admin)
    token = _invited(client, outbox, amy.email)
    signed_in(client, amy)
    assert _accept(client, token).status_code == 200
    db.refresh(grant)
    assert grant.revoked_at is not None
    [event] = db.scalars(
        select(AuditEvent).where(AuditEvent.action == AuditAction.CONSULTANT_ACCESS_REVOKED.value)
    ).all()
    assert event.details == {"reason": "became_member"}

    # Removed from the team later: no access is left behind.
    membership = _membership(db, org, amy)
    assert membership is not None
    db.delete(membership)
    db.flush()
    assert client.get(ORG).status_code == 404


def test_one_email_cannot_be_flooded(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, outbox: MemoryEmailBackend
) -> None:
    monkeypatch.setattr(invitation_service, "RECIPIENT_LIMIT", 2)
    admin, _ = member(MembershipRole.ADMIN)
    signed_in(client, admin)
    for _ in range(2):
        assert _invite(client, "victim.acme@innovaluation.enterprises").status_code == 201
    refused = _invite(client, "victim.acme@innovaluation.enterprises").json()["error"]
    assert refused["code"] == "too_many_requests"
    # Says which rule was hit and when the next invitation is allowed.
    assert refused["message"] == (
        "This email has been invited 2 times in the last hour, the most allowed. "
        "Try again in about 1 hour."
    )
    assert _invite(client, "someone-else.acme@innovaluation.enterprises").status_code == 201
    assert len(outbox.outbox) == 3


def test_invitations_are_limited_per_person(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(invitation_service, "INVITER_LIMIT", 1)
    owner, org_a = member(MembershipRole.OWNER)
    _, org_b = member(MembershipRole.OWNER)
    MembershipFactory.create(organisation=org_b, user=owner, role=MembershipRole.OWNER)
    signed_in(client, owner, org_a)
    assert _invite(client, "a.acme@innovaluation.enterprises").status_code == 201
    client.post(
        "/api/v1/me/active-organisation",
        json={"organisation_id": str(org_b.id)},
        headers=csrf(client),
    )
    assert (
        _invite(client, "b.acme@innovaluation.enterprises").json()["error"]["code"]
        == "too_many_requests"
    )
