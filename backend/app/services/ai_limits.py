"""Daily limits on AI runs: the one door a service goes through before it queues a run.

Two limits, both counted on ``ai_runs`` over a rolling day:

- per organisation and kind of request (the caller's ``limit``), so one team cannot spend
  without end;
- per person across every organisation (``PERSON_DAILY_LIMIT``), so creating or joining
  more organisations does not multiply what one account can spend.

A run counts whatever became of it: a failed call was still sent and paid for.

Both counts are exact. Before counting, the check takes two transaction locks, the
organisation's and then the person's, always in that order and after the caller's own
lock; they are held until the run is committed. Without them two requests arriving
together each read the count before the other's run is written (the caller's own locks are
per idea or per kind of request, so they do not serialise the count).

A test (``tests/services/test_ai_limits.py``) fails when a new place creates an ``AiRun``
without calling ``enforce_ai_limits`` first.
"""

from datetime import timedelta
from typing import Final

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.permissions import OrgContext
from app.models import AiRun
from app.models.enums import AiTouchpoint
from app.services.organisations import enforce_limit

PERIOD: Final = timedelta(days=1)
# As many runs as one organisation may ask for in a day over every kind of request
# (50 scoring proposals, 150 explanations, 100 pieces of advice).
PERSON_DAILY_LIMIT: Final = 300
# No number in the sentence: the limit counts runs, and one request may queue several.
PERSON_RULE: Final = "You have used the AI as often as one person may in one day."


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
    for key in (f"ai-limit:organisation:{ctx.organisation_id}", f"ai-limit:user:{ctx.user.id}"):
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": key})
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
