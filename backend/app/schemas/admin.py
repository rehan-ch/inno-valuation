"""The admin panel (P8.08). Accounts, organisations and how the platform runs; never a
client's results, answers, idea text, advice or reports."""

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.models.enums import MembershipRole, OrganisationStatus


class PageInfo(BaseModel):
    total: int
    page: int
    page_size: int


class AdminUserOut(BaseModel):
    id: uuid.UUID
    name: str
    email: str
    email_verified: bool
    active: bool
    platform_admin: bool
    created_at: datetime
    last_sign_in_at: datetime | None
    organisations: int


class AdminUserPageOut(PageInfo):
    users: list[AdminUserOut]


class AdminMembershipOut(BaseModel):
    organisation_id: uuid.UUID
    organisation_name: str
    organisation_status: OrganisationStatus
    role: MembershipRole


class AdminUserDetailOut(AdminUserOut):
    memberships: list[AdminMembershipOut]


class AdminOrganisationOut(BaseModel):
    id: uuid.UUID
    name: str
    status: OrganisationStatus
    created_at: datetime
    members: int
    # Counts only: how many final readiness results and ideas, never what they say.
    readiness_results: int
    ideas: int


class AdminOrganisationPageOut(PageInfo):
    organisations: list[AdminOrganisationOut]


class CheckOut(BaseModel):
    name: str
    ok: bool
    detail: str


class TotalsOut(BaseModel):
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
    # US dollars with four decimals, at the list prices in config/ai.yml.
    ai_cost_usd_last_30_days: str


class QuestionSetVersionOut(BaseModel):
    version: int
    dimensions: int
    questions: int
    current: bool


class TouchpointVersionOut(BaseModel):
    key: str
    model: str
    prompt_version: str
    enabled: bool


class MethodOut(BaseModel):
    question_sets: list[QuestionSetVersionOut]
    touchpoints: list[TouchpointVersionOut]
    report_template_version: int


class OverviewOut(BaseModel):
    environment: str
    version: str
    checks: list[CheckOut]
    totals: TotalsOut
    method: MethodOut


class UsageLineOut(BaseModel):
    key: str
    label: str
    runs: int
    failed: int
    input_tokens: int
    output_tokens: int
    cost_usd: str


class AiUsageOut(BaseModel):
    days: int
    total: UsageLineOut
    # Newest day first, every day of the window, days without runs included.
    by_day: list[UsageLineOut]
    by_touchpoint: list[UsageLineOut]
    # The organisations that spent most in the window (key is the organisation id).
    top_organisations: list[UsageLineOut]
    # The platform-wide circuit breaker: what the last 24 hours cost, against the most a
    # rolling day may cost before AI requests are paused. Dollars, as decimal strings.
    spent_last_24_hours_usd: str
    daily_spend_limit_usd: str


class FailedReportOut(BaseModel):
    id: uuid.UUID
    organisation_id: uuid.UUID
    organisation_name: str
    created_at: datetime
    # The reason the code gave, in fixed wording.
    error: str | None


class ReportChecksOut(BaseModel):
    days: int
    queued: int
    rendering: int
    ready: int
    failed: int
    failures: list[FailedReportOut]


class AdminAuditEventOut(BaseModel):
    id: uuid.UUID
    at: datetime
    action: str
    action_label: str
    # "Name (email)", or null when the account no longer exists or no one acted (a
    # command run on the server).
    actor: str | None
    # The account or organisation acted on, when there is one.
    subject: str | None


class AdminAuditPageOut(BaseModel):
    events: list[AdminAuditEventOut]
    next_before: str | None


class AdminAuditActionOut(BaseModel):
    action: str
    label: str
