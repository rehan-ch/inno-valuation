"""Platform administration (P8.08): what platform staff may see and do.

Platform admins (``users.is_platform_admin``) look after the platform, not the clients'
work. This module shows them accounts, organisations, how the platform runs, the method
version in use, what the AI costs and whether reports are made, and lets them disable an
account or archive an organisation. It never returns a client's results, answers, idea
text, advice or reports: an admin sees those only the way anyone else does, as a member
or through the consultant access a client gives (that access is the client's consent).

Every change writes an audit event with the admin as the actor. Archiving an organisation
also appears in that organisation's own activity log, so its owners see it.
"""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import redis
from kombu.exceptions import OperationalError as BrokerError
from sqlalchemy import ColumnElement, String, cast, func, or_, select
from sqlalchemy.orm import Session

from app.ai.config import get_ai_config
from app.ai.prompting import prompt_version
from app.ai.touchpoints import SPECS
from app.core.errors import AppError
from app.core.settings import get_settings
from app.models import (
    AiRun,
    AuditEvent,
    ConsultantGrant,
    Idea,
    IqAssessment,
    Membership,
    Organisation,
    ReadinessAssessment,
    Report,
    User,
)
from app.models.enums import (
    AiRunStatus,
    IqAssessmentStatus,
    OrganisationStatus,
    ReadinessStatus,
    ReportStatus,
)
from app.reports.snapshot import TEMPLATE_VERSION
from app.scoring.question_set import QUESTION_SET, load_registry
from app.services import audit_log, users
from app.services.audit import AuditAction, record
from app.services.organisations import enforce_limit

logger = logging.getLogger(__name__)

# How the admin panel locks an account it changes: FOR NO KEY UPDATE. An audit event's
# foreign key to its actor takes KEY SHARE on the actor's row, which FOR UPDATE would block,
# so two admins changing each other's accounts at once could deadlock.
NO_KEY_UPDATE: Final = {"key_share": True}

PAGE_SIZE: Final = 25
MAX_PAGE_SIZE: Final = 100
USAGE_DAYS: Final = 30
MAX_USAGE_DAYS: Final = 365
TOP_ORGANISATIONS: Final = 10
RECENT_REPORT_DAYS: Final = 7
FAILED_REPORTS_SHOWN: Final = 20
# A check of the platform must answer quickly, even when Redis or the worker does not.
HEALTH_TIMEOUT_SECONDS: Final = 1.0
TEST_EMAILS_PER_HOUR: Final = 5

# The events that make up the platform's own trail: everything outside an organisation
# (signing in, password resets, account changes) and every admin action.
ADMIN_ACTIONS: Final = frozenset(
    {
        AuditAction.USER_DISABLED,
        AuditAction.USER_ENABLED,
        AuditAction.ORGANISATION_ARCHIVED,
        AuditAction.ORGANISATION_RESTORED,
        AuditAction.PLATFORM_ADMIN_GRANTED,
        AuditAction.PLATFORM_ADMIN_REVOKED,
        AuditAction.TEST_EMAIL_SENT,
    }
)


def _now() -> datetime:
    return datetime.now(UTC)


def _search(term: str | None, *columns: Any) -> ColumnElement[bool] | None:
    """Case-insensitive "contains" over ``columns``; ``%`` and ``_`` match themselves."""
    if not term or not term.strip():
        return None
    escaped = term.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return or_(*(column.ilike(f"%{escaped}%", escape="\\") for column in columns))


@dataclass(frozen=True, slots=True)
class Page[T]:
    items: list[T]
    total: int
    page: int
    page_size: int


# Accounts


@dataclass(frozen=True, slots=True)
class UserRow:
    user: User
    organisations: int


def list_users(db: Session, *, q: str | None, page: int, page_size: int) -> Page[UserRow]:
    """Accounts, newest first, optionally those whose name or email contains ``q``."""
    where = _search(q, User.email, User.name)
    count = select(func.count()).select_from(User)
    if where is not None:
        count = count.where(where)
    total = int(db.scalar(count) or 0)
    memberships = (
        select(func.count())
        .select_from(Membership)
        .where(Membership.user_id == User.id)
        .correlate(User)
        .scalar_subquery()
    )
    stmt = select(User, memberships).order_by(User.created_at.desc(), User.id.desc())
    if where is not None:
        stmt = stmt.where(where)
    rows = db.execute(stmt.offset((page - 1) * page_size).limit(page_size)).all()
    return Page([UserRow(row[0], int(row[1])) for row in rows], total, page, page_size)


def get_user(db: Session, user_id: uuid.UUID) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise AppError("not_found", "Account not found.", 404)
    return user


def user_memberships(db: Session, user: User) -> list[Membership]:
    return list(
        db.scalars(
            select(Membership)
            .join(Organisation, Organisation.id == Membership.organisation_id)
            .where(Membership.user_id == user.id)
            .order_by(Organisation.name, Organisation.id)
        )
    )


def disable_account(db: Session, admin: User, user_id: uuid.UUID) -> User:
    """Stop an account from signing in and end its sessions at once. Commits."""
    user = db.get(User, user_id, with_for_update=NO_KEY_UPDATE)
    if user is None:
        raise AppError("not_found", "Account not found.", 404)
    if user.id == admin.id:
        raise AppError("own_account", "You cannot disable your own account.", 409)
    if user.is_active:
        users.disable_user(db, user, actor=admin)  # commits
    else:
        db.commit()
    return user


def enable_account(db: Session, admin: User, user_id: uuid.UUID) -> User:
    """Let a disabled account sign in again. Its old sessions stay ended. Commits."""
    user = db.get(User, user_id, with_for_update=NO_KEY_UPDATE)
    if user is None:
        raise AppError("not_found", "Account not found.", 404)
    if not user.is_active:
        user.is_active = True
        record(db, AuditAction.USER_ENABLED, actor=admin, target_type="user", target_id=user.id)
    db.commit()
    return user


def _belongs_to_an_organisation(db: Session, user: User) -> bool:
    member = select(Membership.id).where(Membership.user_id == user.id)
    consultant = select(ConsultantGrant.id).where(
        ConsultantGrant.consultant_user_id == user.id,
        ConsultantGrant.accepted_at.is_not(None),
        ConsultantGrant.revoked_at.is_(None),
        ConsultantGrant.expires_at > datetime.now(UTC),
    )
    return bool(db.scalar(select(or_(member.exists(), consultant.exists()))))


def set_platform_admin(db: Session, user: User, *, admin: bool) -> bool:
    """Make ``user`` platform staff or not, from the command line (no actor). Returns
    whether anything changed. Commits.

    Platform staff belong to no organisation, so an account that is a member of one, or has
    live consultant access to one, is refused. The row lock waits for a join in progress
    (its foreign key holds the user's row), so the check sees it."""
    db.refresh(user, with_for_update=True)
    if user.is_platform_admin == admin:
        return False
    if admin and _belongs_to_an_organisation(db, user):
        raise AppError(
            "account_has_organisation",
            "That account belongs to an organisation. Use an account without one.",
            409,
        )
    user.is_platform_admin = admin
    record(
        db,
        AuditAction.PLATFORM_ADMIN_GRANTED if admin else AuditAction.PLATFORM_ADMIN_REVOKED,
        actor=None,
        target_type="user",
        target_id=user.id,
    )
    db.commit()
    return True


# Organisations


@dataclass(frozen=True, slots=True)
class OrganisationRow:
    organisation: Organisation
    members: int
    readiness_results: int
    ideas: int


def _count_of(model: Any, *conditions: ColumnElement[bool]) -> Any:
    return (
        select(func.count())
        .select_from(model)
        .where(model.organisation_id == Organisation.id, *conditions)
        .correlate(Organisation)
        .scalar_subquery()
    )


def _organisation_rows(stmt: Any) -> Any:
    """``stmt`` (a select of organisations) with the counts of each."""
    return stmt.add_columns(
        _count_of(Membership),
        _count_of(ReadinessAssessment, ReadinessAssessment.status == ReadinessStatus.FINAL),
        _count_of(Idea),
    )


def _rows(db: Session, stmt: Any) -> list[OrganisationRow]:
    return [
        OrganisationRow(row[0], int(row[1]), int(row[2]), int(row[3]))
        for row in db.execute(_organisation_rows(stmt)).all()
    ]


def list_organisations(
    db: Session, *, q: str | None, status: OrganisationStatus | None, page: int, page_size: int
) -> Page[OrganisationRow]:
    """Organisations, newest first, with how many members, final readiness results and ideas
    each has. Counts only: nothing of the work itself."""
    conditions = [
        c
        for c in (
            _search(q, Organisation.name),
            Organisation.status == status if status is not None else None,
        )
        if c is not None
    ]
    total = int(db.scalar(select(func.count()).select_from(Organisation).where(*conditions)) or 0)
    stmt = (
        select(Organisation)
        .where(*conditions)
        .order_by(Organisation.created_at.desc(), Organisation.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return Page(_rows(db, stmt), total, page, page_size)


def organisation_row(db: Session, organisation_id: uuid.UUID) -> OrganisationRow:
    found = _rows(db, select(Organisation).where(Organisation.id == organisation_id))
    if not found:
        raise AppError("not_found", "Organisation not found.", 404)
    return found[0]


def _set_organisation_status(
    db: Session, admin: User, organisation_id: uuid.UUID, status: OrganisationStatus
) -> Organisation:
    org = db.get(Organisation, organisation_id, with_for_update=True)
    if org is None:
        raise AppError("not_found", "Organisation not found.", 404)
    if org.status is not status:
        org.status = status
        record(
            db,
            AuditAction.ORGANISATION_ARCHIVED
            if status is OrganisationStatus.ARCHIVED
            else AuditAction.ORGANISATION_RESTORED,
            actor=admin,
            organisation_id=org.id,
            target_type="organisation",
            target_id=org.id,
        )
    db.commit()
    return org


def archive_organisation(db: Session, admin: User, organisation_id: uuid.UUID) -> Organisation:
    """Make an organisation view-only for everyone in it: nothing is deleted, and the AI and
    reports stop for it (see docs/decisions.md 2026-10-13). Commits."""
    return _set_organisation_status(db, admin, organisation_id, OrganisationStatus.ARCHIVED)


def restore_organisation(db: Session, admin: User, organisation_id: uuid.UUID) -> Organisation:
    return _set_organisation_status(db, admin, organisation_id, OrganisationStatus.ACTIVE)


# How the platform runs


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    ok: bool
    detail: str


def _redis_check() -> Check:
    try:
        client = redis.Redis.from_url(
            get_settings().redis_url,
            socket_timeout=HEALTH_TIMEOUT_SECONDS,
            socket_connect_timeout=HEALTH_TIMEOUT_SECONDS,
        )
        client.ping()
    except redis.RedisError:
        return Check("Queue (Redis)", ok=False, detail="Not reachable.")
    return Check("Queue (Redis)", ok=True, detail="Reachable.")


def _worker_check() -> Check:
    from app.jobs.celery_app import celery_app  # noqa: PLC0415 (imports the task modules)

    try:
        replies = celery_app.control.ping(timeout=HEALTH_TIMEOUT_SECONDS) or []
    except Exception:
        replies = []
    if not replies:
        return Check("Background worker", ok=False, detail="No worker answered.")
    return Check(
        "Background worker",
        ok=True,
        detail="1 worker answered." if len(replies) == 1 else f"{len(replies)} workers answered.",
    )


def _email_check() -> Check:
    settings = get_settings()
    if settings.resend_api_key:
        return Check("Email", ok=True, detail=f"Sent through Resend from {settings.email_from}.")
    if settings.is_deployed:
        return Check("Email", ok=False, detail="No RESEND_API_KEY: no email can be sent.")
    return Check("Email", ok=True, detail="Development: emails stay on this machine.")


def _ai_check() -> Check:
    if get_settings().anthropic_api_key:
        return Check("AI", ok=True, detail="Key set: the AI features are on.")
    return Check("AI", ok=False, detail="No ANTHROPIC_API_KEY: the AI features are hidden.")


# Replaced in tests, which have no Redis and no worker.
SERVICE_CHECKS: list[Any] = [_redis_check, _worker_check]


def health_checks(db: Session) -> list[Check]:
    db.execute(select(1))  # the request got here, so the database answers
    checks = [Check("Database", ok=True, detail="Reachable.")]
    checks += [check() for check in SERVICE_CHECKS]
    return [*checks, _email_check(), _ai_check()]


@dataclass(frozen=True, slots=True)
class Totals:
    users: int
    active_users: int
    unverified_users: int
    platform_admins: int
    organisations: int
    archived_organisations: int
    readiness_results: int
    ideas: int
    confirmed_iq_assessments: int
    reports_ready: int
    ai_runs_last_day: int
    ai_cost_micro_usd_last_30_days: int


def totals(db: Session) -> Totals:
    now = _now()
    users = db.execute(
        select(
            func.count(),
            func.count().filter(User.is_active),
            func.count().filter(User.email_verified_at.is_(None)),
            func.count().filter(User.is_platform_admin),
        ).select_from(User)
    ).one()
    orgs = db.execute(
        select(
            func.count(), func.count().filter(Organisation.status == OrganisationStatus.ARCHIVED)
        ).select_from(Organisation)
    ).one()
    ai = db.execute(
        select(
            func.count().filter(AiRun.created_at > now - timedelta(days=1)),
            func.coalesce(
                func.sum(AiRun.cost_micro_usd).filter(
                    AiRun.created_at > now - timedelta(days=USAGE_DAYS)
                ),
                0,
            ),
        ).select_from(AiRun)
    ).one()

    def count(model: Any, *conditions: ColumnElement[bool]) -> int:
        return int(db.scalar(select(func.count()).select_from(model).where(*conditions)) or 0)

    return Totals(
        users=int(users[0]),
        active_users=int(users[1]),
        unverified_users=int(users[2]),
        platform_admins=int(users[3]),
        organisations=int(orgs[0]),
        archived_organisations=int(orgs[1]),
        readiness_results=count(
            ReadinessAssessment, ReadinessAssessment.status == ReadinessStatus.FINAL
        ),
        ideas=count(Idea),
        confirmed_iq_assessments=count(
            IqAssessment, IqAssessment.status == IqAssessmentStatus.CONFIRMED
        ),
        reports_ready=count(Report, Report.status == ReportStatus.READY),
        ai_runs_last_day=int(ai[0]),
        ai_cost_micro_usd_last_30_days=int(ai[1]),
    )


# The method in use (read-only)


@dataclass(frozen=True, slots=True)
class QuestionSetVersion:
    version: int
    dimensions: int
    questions: int
    current: bool


@dataclass(frozen=True, slots=True)
class TouchpointVersion:
    key: str
    model: str
    prompt_version: str
    enabled: bool


@dataclass(frozen=True, slots=True)
class MethodVersions:
    question_sets: list[QuestionSetVersion]
    touchpoints: list[TouchpointVersion]
    report_template_version: int


def method_versions() -> MethodVersions:
    config = get_ai_config()
    return MethodVersions(
        question_sets=[
            QuestionSetVersion(
                version=version,
                dimensions=len(qs.dimension_keys),
                questions=len(qs.all_question_ids()),
                current=version == QUESTION_SET.version,
            )
            for version, qs in sorted(load_registry().items(), reverse=True)
        ],
        touchpoints=[
            TouchpointVersion(
                key=str(key),
                model=config.touchpoint(key).model,
                prompt_version=prompt_version(str(key)),
                enabled=config.touchpoint(key).enabled,
            )
            for key in SPECS
        ],
        report_template_version=TEMPLATE_VERSION,
    )


# What the AI costs


@dataclass(frozen=True, slots=True)
class UsageLine:
    """Runs, failures, tokens and cost of one day, one kind of request or one organisation."""

    key: str
    label: str
    runs: int
    failed: int
    input_tokens: int
    output_tokens: int
    cost_micro_usd: int


@dataclass(frozen=True, slots=True)
class Usage:
    days: int
    total: UsageLine
    by_day: list[UsageLine]
    by_touchpoint: list[UsageLine]
    top_organisations: list[UsageLine]


def _sums() -> tuple[Any, ...]:
    return (
        func.count(),
        func.count().filter(AiRun.status == AiRunStatus.FAILED),
        func.coalesce(func.sum(AiRun.input_tokens), 0),
        func.coalesce(func.sum(AiRun.output_tokens), 0),
        func.coalesce(func.sum(AiRun.cost_micro_usd), 0),
    )


def _line(key: str, label: str, row: Sequence[Any]) -> UsageLine:
    return UsageLine(key, label, *(int(value) for value in row))


def ai_usage(db: Session, *, days: int) -> Usage:
    """AI runs over the last ``days`` days (UTC), in total, per day, per kind of request and
    for the organisations that spent most. A run counts whatever became of it."""
    since = datetime.combine(_now().date() - timedelta(days=days - 1), datetime.min.time(), UTC)
    window = AiRun.created_at >= since
    total = db.execute(select(*_sums()).where(window)).one()
    day = func.date(func.timezone("UTC", AiRun.created_at))
    by_day = {
        row[0]: row[1:]
        for row in db.execute(select(day, *_sums()).where(window).group_by(day)).all()
    }
    zero = (0, 0, 0, 0, 0)
    days_shown = [since.date() + timedelta(days=i) for i in range(days)]
    by_touchpoint = db.execute(
        select(cast(AiRun.touchpoint, String), *_sums())
        .where(window)
        .group_by(AiRun.touchpoint)
        .order_by(func.sum(AiRun.cost_micro_usd).desc())
    ).all()
    cost = func.sum(AiRun.cost_micro_usd)
    top = db.execute(
        select(AiRun.organisation_id, Organisation.name, *_sums())
        .join(Organisation, Organisation.id == AiRun.organisation_id)
        .where(window)
        .group_by(AiRun.organisation_id, Organisation.name)
        .order_by(cost.desc(), AiRun.organisation_id)
        .limit(TOP_ORGANISATIONS)
    ).all()
    return Usage(
        days=days,
        total=_line("total", "All requests", total),
        by_day=[
            _line(d.isoformat(), d.isoformat(), by_day.get(d, zero)) for d in reversed(days_shown)
        ],
        by_touchpoint=[_line(row[0], row[0].replace("_", " "), row[1:]) for row in by_touchpoint],
        top_organisations=[_line(str(row[0]), row[1], row[2:]) for row in top],
    )


# Whether reports are made


@dataclass(frozen=True, slots=True)
class ReportChecks:
    days: int
    queued: int
    rendering: int
    ready: int
    failed: int
    failures: list[tuple[Report, str]]  # the report and its organisation's name


def report_checks(db: Session) -> ReportChecks:
    """Reports asked for in the last week, by status, and the latest failures with the
    reason the code gave (fixed wording, never client text)."""
    since = _now() - timedelta(days=RECENT_REPORT_DAYS)
    counts: dict[ReportStatus, int] = {
        row[0]: int(row[1])
        for row in db.execute(
            select(Report.status, func.count())
            .where(Report.created_at > since)
            .group_by(Report.status)
        )
    }
    failures = db.execute(
        select(Report, Organisation.name)
        .join(Organisation, Organisation.id == Report.organisation_id)
        .where(Report.status == ReportStatus.FAILED, Report.created_at > since)
        .order_by(Report.created_at.desc())
        .limit(FAILED_REPORTS_SHOWN)
    ).all()
    return ReportChecks(
        days=RECENT_REPORT_DAYS,
        queued=counts.get(ReportStatus.QUEUED, 0),
        rendering=counts.get(ReportStatus.RENDERING, 0),
        ready=counts.get(ReportStatus.READY, 0),
        failed=counts.get(ReportStatus.FAILED, 0),
        failures=[(row[0], row[1]) for row in failures],
    )


def send_test_email(db: Session, admin: User) -> None:
    """Queue an email to the admin's own address, to prove delivery works end to end.
    At most ``TEST_EMAILS_PER_HOUR`` an hour per admin. Commits, then queues."""
    from app.jobs.tasks.emails import send_test_email as task  # noqa: PLC0415

    db.execute(select(User.id).where(User.id == admin.id).with_for_update(key_share=True))
    enforce_limit(
        db,
        AuditEvent.created_at,
        AuditEvent.action == AuditAction.TEST_EMAIL_SENT,
        AuditEvent.actor_user_id == admin.id,
        limit=TEST_EMAILS_PER_HOUR,
        period=timedelta(hours=1),
        rule=f"You have sent {TEST_EMAILS_PER_HOUR} test emails in the last hour, the most "
        "allowed.",
    )
    event = record(
        db, AuditAction.TEST_EMAIL_SENT, actor=admin, target_type="user", target_id=admin.id
    )
    db.commit()
    try:
        task.delay(str(admin.id), str(event.id))
    except BrokerError as error:
        # Nothing was sent, so the trail must not say so and the hourly count must not grow.
        logger.exception("Could not queue the test email for user %s", admin.id)
        db.delete(event)
        db.commit()
        raise AppError(
            "queue_unavailable",
            "The email could not be queued: the job queue is not reachable. "
            "See the queue and worker checks above.",
            503,
        ) from error


# The platform's own trail


def _admin_trail() -> ColumnElement[bool]:
    return or_(
        AuditEvent.organisation_id.is_(None),
        AuditEvent.action.in_([action.value for action in ADMIN_ACTIONS]),
    )


def audit_page(
    db: Session, *, action: str | None, before: str | None, limit: int
) -> tuple[list[AuditEvent], str | None]:
    """The platform's own events, newest first: sign-ins, account changes and every admin
    action. An organisation's own work is in its activity log, not here."""
    stmt = select(AuditEvent).where(_admin_trail())
    if action is not None:
        stmt = stmt.where(AuditEvent.action == action)
    stmt = stmt.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
    return audit_log.keyset_page(db, stmt, before=before, limit=limit)


def audit_actions(db: Session) -> list[str]:
    return sorted(db.scalars(select(AuditEvent.action).where(_admin_trail()).distinct()).all())


def names(
    db: Session, events: Sequence[AuditEvent]
) -> tuple[dict[uuid.UUID, str], dict[uuid.UUID, str]]:
    """The people (name and email) and organisations the events mention."""
    user_ids = {e.actor_user_id for e in events if e.actor_user_id is not None} | {
        e.target_id for e in events if e.target_type == "user" and e.target_id is not None
    }
    org_ids = {e.organisation_id for e in events if e.organisation_id is not None}
    people = (
        {
            row[0]: f"{row[1]} ({row[2]})"
            for row in db.execute(
                select(User.id, User.name, User.email).where(User.id.in_(user_ids))
            )
        }
        if user_ids
        else {}
    )
    orgs = (
        {
            row[0]: row[1]
            for row in db.execute(
                select(Organisation.id, Organisation.name).where(Organisation.id.in_(org_ids))
            )
        }
        if org_ids
        else {}
    )
    return people, orgs
