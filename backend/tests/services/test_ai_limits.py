"""Daily limits on AI runs (P8.01): per organisation, per person across organisations, and
no way to queue a run that skips them."""

import ast
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session

from app.core.permissions import OrgContext, OrgRole
from app.core.settings import Settings
from app.models import AiRun, Organisation, User
from app.models.enums import AiTouchpoint, MembershipRole
from app.services import ai_limits, ideas
from app.services.ai_limits import enforce_ai_limits
from tests.ai.support import RecordedAiClient
from tests.api.flows import IDEAS, READINESS, add_idea, as_user, finish_readiness
from tests.api.helpers import csrf, member
from tests.factories import AiRunFactory, OrganisationFactory

UseAi = Callable[..., RecordedAiClient]

APP = Path(ai_limits.__file__).resolve().parents[1]
EXPLAIN = f"{READINESS}/questions/customer_journey_2/explanation"


def _run_count(db: Session) -> int:
    return int(db.scalar(select(func.count()).select_from(AiRun)) or 0)


def test_a_person_is_limited_across_organisations(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Runs the person asked for in another organisation count against them here."""
    monkeypatch.setattr(ai_limits, "PERSON_DAILY_LIMIT", 3)
    person, org = member(MembershipRole.MEMBER)
    elsewhere = OrganisationFactory.create()
    AiRunFactory.create_batch(3, organisation=elsewhere, requested_by_user_id=person.id)
    as_user(client, person, org)

    refused = client.post(EXPLAIN, headers=csrf(client))

    assert refused.status_code == 429
    assert refused.json()["error"]["code"] == "too_many_requests"
    assert "as often as one person may" in refused.json()["error"]["message"]
    assert "Try again in about 24 hours" in refused.json()["error"]["message"]
    assert _run_count(db) == 3


def test_other_people_do_not_use_up_a_persons_limit(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ai_limits, "PERSON_DAILY_LIMIT", 3)
    person, org = member(MembershipRole.MEMBER)
    colleague, _ = member(MembershipRole.MEMBER, org)
    AiRunFactory.create_batch(
        3,
        organisation=org,
        requested_by_user_id=colleague.id,
        touchpoint=AiTouchpoint.PROPOSE_IQ_SCORES,
    )
    as_user(client, person, org)

    asked = client.post(EXPLAIN, headers=csrf(client))

    assert asked.status_code in {200, 202}, asked.text
    assert _run_count(db) == 4


def test_scoring_proposals_have_a_daily_limit(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ideas, "DAILY_LIMIT", 2)
    owner, org = member(MembershipRole.OWNER)
    AiRunFactory.create_batch(2, organisation=org, touchpoint=AiTouchpoint.PROPOSE_IQ_SCORES)
    as_user(client, owner, org)
    idea_id = add_idea(client)

    refused = client.post(f"{IDEAS}/{idea_id}/assessments", headers=csrf(client))

    assert refused.status_code == 429
    assert "scoring proposals" in refused.json()["error"]["message"]
    assert _run_count(db) == 2


def test_a_request_for_several_runs_fits_whole_or_not_at_all(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Advice queues up to four runs. With room for three under the person's limit, none
    is queued."""
    monkeypatch.setattr(ai_limits, "PERSON_DAILY_LIMIT", 5)
    owner, org = member(MembershipRole.OWNER)
    as_user(client, owner, org)
    assessment_id = finish_readiness(client)
    elsewhere = OrganisationFactory.create()
    AiRunFactory.create_batch(2, organisation=elsewhere, requested_by_user_id=owner.id)

    refused = client.post(
        f"{READINESS}/assessments/{assessment_id}/advice", json={}, headers=csrf(client)
    )

    assert refused.status_code == 429
    assert "as often as one person may" in refused.json()["error"]["message"]
    assert _run_count(db) == 2


def test_the_platform_pauses_the_ai_once_a_days_spending_reaches_its_limit(
    client: TestClient,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Spending anywhere on the platform counts; spending older than a day does not."""
    monkeypatch.setattr(
        ai_limits,
        "get_settings",
        lambda: Settings(_env_file=None, ai_daily_spend_limit_usd=Decimal(2)),
    )
    person, org = member(MembershipRole.MEMBER)
    elsewhere = OrganisationFactory.create()
    AiRunFactory.create(organisation=elsewhere, cost_micro_usd=1_500_000)
    AiRunFactory.create(
        organisation=elsewhere,
        cost_micro_usd=5_000_000,
        created_at=datetime.now(UTC) - ai_limits.PERIOD - timedelta(minutes=1),
    )
    as_user(client, person, org)
    assert client.post(EXPLAIN, headers=csrf(client)).status_code in {200, 202}

    AiRunFactory.create(organisation=elsewhere, cost_micro_usd=500_000)
    # Another question, so it is a new run rather than the explanation already made.
    another = EXPLAIN.replace("customer_journey_2", "customer_journey_3")
    paused = client.post(another, headers=csrf(client))
    assert paused.status_code == 503
    assert paused.json()["error"]["code"] == "ai_paused"
    assert "your work is saved" in paused.json()["error"]["message"]
    assert "reached the limit of 2 USD" in caplog.text


def test_the_limit_must_name_what_it_counts(db: Session) -> None:
    person, org = member(MembershipRole.OWNER)
    ctx = OrgContext(user=person, organisation=org, role=OrgRole.OWNER)
    with pytest.raises(ValueError, match="touchpoints"):
        enforce_ai_limits(db, ctx, limit=1, rule="x")
    with pytest.raises(ValueError, match="at least one"):
        enforce_ai_limits(db, ctx, AiTouchpoint.EXPLAIN_QUESTION, limit=1, rule="x", runs=0)


def _calls(function: ast.AST, name: str) -> list[int]:
    """Line numbers where ``function`` calls ``name`` (as ``name(...)`` or ``x.name(...)``)."""
    lines = []
    for node in ast.walk(function):
        if not isinstance(node, ast.Call):
            continue
        callee = node.func
        called = (
            callee.id
            if isinstance(callee, ast.Name)
            else callee.attr
            if isinstance(callee, ast.Attribute)
            else None
        )
        if called == name:
            lines.append(node.lineno)
    return lines


def test_every_place_that_queues_an_ai_run_checks_the_limits_first() -> None:
    """Read from the source, so a new AI feature cannot forget the limits: any function
    that builds an ``AiRun`` must call ``enforce_ai_limits`` on an earlier line."""
    creators: list[str] = []
    unlimited: list[str] = []
    for path in sorted(APP.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for function in ast.walk(tree):
            if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            built = _calls(function, "AiRun")
            if not built:
                continue
            where = f"{path.relative_to(APP)}:{function.name}"
            creators.append(where)
            checked = _calls(function, "enforce_ai_limits")
            if not checked or min(checked) > min(built):
                unlimited.append(where)
        # An AiRun built outside any function would escape the walk above.
        module_level = [
            node.lineno
            for node in tree.body
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
            and _calls(node, "AiRun")
        ]
        assert not module_level, f"{path.relative_to(APP)} builds an AiRun at module level"

    assert unlimited == []
    # The three ways to ask the AI today. A new one belongs in this list, limited.
    assert creators == [
        "services/advice.py:request",
        "services/explanations.py:request",
        "services/ideas.py:request_assessment",
    ]


def _held_elsewhere(db_engine: Engine, key: str) -> bool:
    """True when another transaction holds the advisory lock on ``key``."""
    with Session(db_engine) as other:
        free = other.scalar(
            text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": key}
        )
        other.rollback()
    return not free


def test_the_counts_are_taken_under_locks_held_until_the_run_is_committed(
    db_engine: Engine,
) -> None:
    """Two requests arriving together must not both read the count before either run is
    written: the organisation's and the person's lock stay taken until commit."""
    org = Organisation(id=uuid.uuid4(), name="Locks")
    person = User(id=uuid.uuid4(), email="locks.acme@innovaluation.enterprises", name="Locks")
    ctx = OrgContext(organisation=org, user=person, role=OrgRole.OWNER)
    keys = [f"ai-limit:organisation:{org.id}", f"ai-limit:user:{person.id}"]
    with Session(db_engine) as asking:
        enforce_ai_limits(
            asking, ctx, AiTouchpoint.EXPLAIN_QUESTION, limit=10, rule="Limit reached."
        )
        assert [_held_elsewhere(db_engine, key) for key in keys] == [True, True]
        asking.rollback()
    assert [_held_elsewhere(db_engine, key) for key in keys] == [False, False]
