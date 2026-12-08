"""Daily limits on AI runs: the one door a service goes through before it queues a run.

Two limits, both counted on ``ai_runs`` over a rolling day:

- per organisation and kind of request (the caller's ``limit``), so one team cannot spend
  without end;
- per person across every organisation (``PERSON_DAILY_LIMIT``), so creating or joining
  more organisations does not multiply what one account can spend.

A run counts whatever became of it: a failed call was still sent and paid for.

The caller holds its own lock (the idea row, or the organisation's advisory lock), which
makes the organisation count exact. The person count is exact within one organisation; two
requests by the same person in two organisations at the same instant can pass it by one
request. That is accepted: it is a ceiling on spending, not an entitlement.

A test (``tests/services/test_ai_limits.py``) fails when a new place creates an ``AiRun``
without calling ``enforce_ai_limits`` first.
"""

from datetime import timedelta
from typing import Final

from sqlalchemy.orm import Session

from app.core.permissions import OrgContext
from app.models import AiRun
from app.models.enums import AiTouchpoint
from app.services.organisations import enforce_limit

PERIOD: Final = timedelta(days=1)
# As many runs as one organisation may ask for in a day over every kind of request
# (50 scoring proposals, 150 explanations, 100 pieces of advice).
PERSON_DAILY_LIMIT: Final = 300
PERSON_RULE: Final = (
    f"You have asked the AI {PERSON_DAILY_LIMIT} times in the last day, the most one person may."
)


def enforce_ai_limits(
    db: Session,
    ctx: OrgContext,
    *touchpoints: AiTouchpoint,
    limit: int,
    rule: str,
    runs: int = 1,
) -> None:
    """Refuse with 429 unless ``runs`` more runs fit under both daily limits.

    ``touchpoints`` are the kinds of run counted together against the organisation's
    ``limit``; ``rule`` is the full sentence shown when that limit is reached. A request
    that queues several runs passes ``runs`` so that all of them fit or none is queued.
    """
    if not touchpoints:
        raise ValueError("Name the touchpoints this limit counts.")
    if runs < 1:
        raise ValueError("A request queues at least one run.")
    enforce_limit(
        db,
        AiRun.created_at,
        AiRun.organisation_id == ctx.organisation_id,
        AiRun.touchpoint.in_(touchpoints),
        limit=limit - runs + 1,
        period=PERIOD,
        rule=rule,
    )
    enforce_limit(
        db,
        AiRun.created_at,
        AiRun.requested_by_user_id == ctx.user.id,
        limit=PERSON_DAILY_LIMIT - runs + 1,
        period=PERIOD,
        rule=PERSON_RULE,
    )
