"""The admin panel (P8.08), for platform staff only (``users.is_platform_admin``). Anyone
else gets 404 on every route here.

No route returns a client's results, answers, idea text, advice or reports; an admin sees
those only as a member or through the consultant access a client gives. Every change is
recorded in the audit trail with the admin as the actor.
"""

import uuid
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.deps import get_db, platform_admin
from app.core.settings import get_settings
from app.models import User
from app.models.enums import OrganisationStatus
from app.schemas.admin import (
    AdminAuditActionOut,
    AdminAuditEventOut,
    AdminAuditPageOut,
    AdminMembershipOut,
    AdminOrganisationOut,
    AdminOrganisationPageOut,
    AdminUserDetailOut,
    AdminUserOut,
    AdminUserPageOut,
    AiUsageOut,
    CheckOut,
    FailedReportOut,
    MethodOut,
    OverviewOut,
    QuestionSetVersionOut,
    ReportChecksOut,
    TotalsOut,
    TouchpointVersionOut,
    UsageLineOut,
)
from app.schemas.common import MessageOut
from app.services import admin, ai_limits, audit_log
from app.services.admin import OrganisationRow, UsageLine

router = APIRouter(prefix="/admin", tags=["admin"])

Search = Annotated[str | None, Query(max_length=200)]
PageNumber = Annotated[int, Query(ge=1, le=10_000)]
PageSize = Annotated[int, Query(ge=1, le=admin.MAX_PAGE_SIZE)]
Days = Annotated[int, Query(ge=1, le=admin.MAX_USAGE_DAYS)]
Action = Annotated[str | None, Query(max_length=64)]
Cursor = Annotated[str | None, Query(max_length=200)]
AuditLimit = Annotated[int, Query(ge=1, le=audit_log.MAX_PAGE_SIZE)]


def _dollars(micro_usd: int) -> str:
    """Millionths of a US dollar as dollars with four decimals, rounded half up."""
    return str((Decimal(micro_usd) / 1_000_000).quantize(Decimal("0.0001"), ROUND_HALF_UP))


def _user_out(user: User, organisations: int) -> AdminUserOut:
    return AdminUserOut(
        id=user.id,
        name=user.name,
        email=user.email,
        email_verified=user.email_verified_at is not None,
        active=user.is_active,
        platform_admin=user.is_platform_admin,
        created_at=user.created_at,
        last_sign_in_at=user.last_login_at,
        organisations=organisations,
    )


def _user_detail(db: Session, user: User) -> AdminUserDetailOut:
    memberships = admin.user_memberships(db, user)
    return AdminUserDetailOut(
        **_user_out(user, len(memberships)).model_dump(),
        memberships=[
            AdminMembershipOut(
                organisation_id=m.organisation_id,
                organisation_name=m.organisation.name,
                organisation_status=m.organisation.status,
                role=m.role,
            )
            for m in memberships
        ],
    )


def _organisation_out(row: OrganisationRow) -> AdminOrganisationOut:
    org = row.organisation
    return AdminOrganisationOut(
        id=org.id,
        name=org.name,
        status=org.status,
        created_at=org.created_at,
        members=row.members,
        readiness_results=row.readiness_results,
        ideas=row.ideas,
    )


def _usage_out(line: UsageLine) -> UsageLineOut:
    return UsageLineOut(
        key=line.key,
        label=line.label,
        runs=line.runs,
        failed=line.failed,
        input_tokens=line.input_tokens,
        output_tokens=line.output_tokens,
        cost_usd=_dollars(line.cost_micro_usd),
    )


@router.get("/overview", response_model=OverviewOut, status_code=status.HTTP_200_OK)
def overview(_: User = Depends(platform_admin), db: Session = Depends(get_db)) -> OverviewOut:
    """How the platform runs: its services, its size and the method version in use."""
    settings = get_settings()
    totals = admin.totals(db)
    method = admin.method_versions()
    return OverviewOut(
        environment=settings.environment,
        version=settings.app_version,
        checks=[CheckOut(name=c.name, ok=c.ok, detail=c.detail) for c in admin.health_checks(db)],
        totals=TotalsOut(
            users=totals.users,
            active_users=totals.active_users,
            unverified_users=totals.unverified_users,
            platform_admins=totals.platform_admins,
            organisations=totals.organisations,
            archived_organisations=totals.archived_organisations,
            readiness_results=totals.readiness_results,
            ideas=totals.ideas,
            confirmed_iq_assessments=totals.confirmed_iq_assessments,
            reports_ready=totals.reports_ready,
            ai_runs_last_day=totals.ai_runs_last_day,
            ai_cost_usd_last_30_days=_dollars(totals.ai_cost_micro_usd_last_30_days),
        ),
        method=MethodOut(
            question_sets=[
                QuestionSetVersionOut(
                    version=q.version,
                    dimensions=q.dimensions,
                    questions=q.questions,
                    current=q.current,
                )
                for q in method.question_sets
            ],
            touchpoints=[
                TouchpointVersionOut(
                    key=t.key, model=t.model, prompt_version=t.prompt_version, enabled=t.enabled
                )
                for t in method.touchpoints
            ],
            report_template_version=method.report_template_version,
        ),
    )


@router.get("/users", response_model=AdminUserPageOut, status_code=status.HTTP_200_OK)
def list_users(
    *,
    q: Search = None,
    page: PageNumber = 1,
    page_size: PageSize = admin.PAGE_SIZE,
    _: User = Depends(platform_admin),
    db: Session = Depends(get_db),
) -> AdminUserPageOut:
    """Accounts, newest first; ``q`` matches part of a name or an email."""
    found = admin.list_users(db, q=q, page=page, page_size=page_size)
    return AdminUserPageOut(
        users=[_user_out(row.user, row.organisations) for row in found.items],
        total=found.total,
        page=found.page,
        page_size=found.page_size,
    )


@router.get("/users/{user_id}", response_model=AdminUserDetailOut, status_code=status.HTTP_200_OK)
def get_user(
    user_id: uuid.UUID, _: User = Depends(platform_admin), db: Session = Depends(get_db)
) -> AdminUserDetailOut:
    return _user_detail(db, admin.get_user(db, user_id))


@router.post(
    "/users/{user_id}/disable", response_model=AdminUserDetailOut, status_code=status.HTTP_200_OK
)
def disable_user(
    user_id: uuid.UUID, me: User = Depends(platform_admin), db: Session = Depends(get_db)
) -> AdminUserDetailOut:
    """Stop the account from signing in and end its sessions at once."""
    return _user_detail(db, admin.disable_account(db, me, user_id))


@router.post(
    "/users/{user_id}/enable", response_model=AdminUserDetailOut, status_code=status.HTTP_200_OK
)
def enable_user(
    user_id: uuid.UUID, me: User = Depends(platform_admin), db: Session = Depends(get_db)
) -> AdminUserDetailOut:
    """Let the account sign in again. Sessions ended by disabling stay ended."""
    return _user_detail(db, admin.enable_account(db, me, user_id))


@router.get(
    "/organisations", response_model=AdminOrganisationPageOut, status_code=status.HTTP_200_OK
)
def list_organisations(
    *,
    q: Search = None,
    organisation_status: Annotated[OrganisationStatus | None, Query(alias="status")] = None,
    page: PageNumber = 1,
    page_size: PageSize = admin.PAGE_SIZE,
    _: User = Depends(platform_admin),
    db: Session = Depends(get_db),
) -> AdminOrganisationPageOut:
    """Organisations, newest first; ``q`` matches part of the name."""
    found = admin.list_organisations(
        db, q=q, status=organisation_status, page=page, page_size=page_size
    )
    return AdminOrganisationPageOut(
        organisations=[_organisation_out(row) for row in found.items],
        total=found.total,
        page=found.page,
        page_size=found.page_size,
    )


@router.post(
    "/organisations/{organisation_id}/archive",
    response_model=AdminOrganisationOut,
    status_code=status.HTTP_200_OK,
)
def archive_organisation(
    organisation_id: uuid.UUID, me: User = Depends(platform_admin), db: Session = Depends(get_db)
) -> AdminOrganisationOut:
    """Make the organisation view-only for everyone in it. Nothing is deleted."""
    admin.archive_organisation(db, me, organisation_id)
    return _organisation_out(admin.organisation_row(db, organisation_id))


@router.post(
    "/organisations/{organisation_id}/restore",
    response_model=AdminOrganisationOut,
    status_code=status.HTTP_200_OK,
)
def restore_organisation(
    organisation_id: uuid.UUID, me: User = Depends(platform_admin), db: Session = Depends(get_db)
) -> AdminOrganisationOut:
    admin.restore_organisation(db, me, organisation_id)
    return _organisation_out(admin.organisation_row(db, organisation_id))


@router.get("/ai-usage", response_model=AiUsageOut, status_code=status.HTTP_200_OK)
def ai_usage(
    days: Days = admin.USAGE_DAYS, _: User = Depends(platform_admin), db: Session = Depends(get_db)
) -> AiUsageOut:
    """AI runs, tokens and cost over the last ``days`` days (UTC)."""
    usage = admin.ai_usage(db, days=days)
    return AiUsageOut(
        days=usage.days,
        total=_usage_out(usage.total),
        by_day=[_usage_out(line) for line in usage.by_day],
        by_touchpoint=[_usage_out(line) for line in usage.by_touchpoint],
        top_organisations=[_usage_out(line) for line in usage.top_organisations],
        spent_last_24_hours_usd=_dollars(ai_limits.platform_spend_micro_usd(db)),
        daily_spend_limit_usd=f"{get_settings().ai_daily_spend_limit_usd:.2f}",
    )


@router.get("/reports", response_model=ReportChecksOut, status_code=status.HTTP_200_OK)
def report_checks(
    _: User = Depends(platform_admin), db: Session = Depends(get_db)
) -> ReportChecksOut:
    """Reports asked for in the last week by status, and the latest failures."""
    checks = admin.report_checks(db)
    return ReportChecksOut(
        days=checks.days,
        queued=checks.queued,
        rendering=checks.rendering,
        ready=checks.ready,
        failed=checks.failed,
        failures=[
            FailedReportOut(
                id=report.id,
                organisation_id=report.organisation_id,
                organisation_name=name,
                created_at=report.created_at,
                error=report.error,
            )
            for report, name in checks.failures
        ],
    )


@router.post("/test-email", response_model=MessageOut, status_code=status.HTTP_202_ACCEPTED)
def send_test_email(
    me: User = Depends(platform_admin), db: Session = Depends(get_db)
) -> MessageOut:
    """Send a test email to your own address, to prove delivery works."""
    admin.send_test_email(db, me)
    return MessageOut(message=f"A test email is on its way to {me.email}.")


@router.get("/audit", response_model=AdminAuditPageOut, status_code=status.HTTP_200_OK)
def audit(
    *,
    action: Action = None,
    before: Cursor = None,
    limit: AuditLimit = audit_log.PAGE_SIZE,
    _: User = Depends(platform_admin),
    db: Session = Depends(get_db),
) -> AdminAuditPageOut:
    """The platform's own trail, newest first: sign-ins, account changes and admin actions."""
    events, next_before = admin.audit_page(db, action=action, before=before, limit=limit)
    people, orgs = admin.names(db, events)
    return AdminAuditPageOut(
        events=[
            AdminAuditEventOut(
                id=event.id,
                at=event.created_at,
                action=event.action,
                action_label=audit_log.action_label(event.action),
                actor=people.get(event.actor_user_id) if event.actor_user_id else None,
                subject=(
                    people.get(event.target_id)
                    if event.target_type == "user" and event.target_id
                    else orgs.get(event.organisation_id)
                    if event.organisation_id
                    else None
                ),
            )
            for event in events
        ],
        next_before=next_before,
    )


@router.get(
    "/audit/actions", response_model=list[AdminAuditActionOut], status_code=status.HTTP_200_OK
)
def audit_actions(
    _: User = Depends(platform_admin), db: Session = Depends(get_db)
) -> list[AdminAuditActionOut]:
    return [
        AdminAuditActionOut(action=action, label=audit_log.action_label(action))
        for action in admin.audit_actions(db)
    ]
