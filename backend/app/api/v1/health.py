import logging
from typing import Final, Literal

from fastapi import APIRouter, Depends, status
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.deps import get_db
from app.core.errors import AppError
from app.core.redis_check import redis_answers
from app.core.settings import get_settings
from app.schemas.health import HealthOut, ReadyOut

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])

READY_TIMEOUT_SECONDS: Final = 1.0  # how long the ready check waits for Redis


@router.get("/health", response_model=HealthOut, status_code=status.HTTP_200_OK)
def health(db: Session = Depends(get_db)) -> HealthOut:
    try:
        db.execute(text("SELECT 1"))
        database: Literal["ok", "error"] = "ok"
    except SQLAlchemyError:
        logger.warning("Health check could not reach the database")
        database = "error"
    return HealthOut(
        status="ok",
        database=database,
        version=get_settings().app_version,
    )


def queue_answers() -> bool:
    """Redis, which holds the queue of background jobs. A dependency, so that tests, which
    have no Redis, can put a stand-in in its place."""
    return redis_answers(get_settings().redis_url, READY_TIMEOUT_SECONDS)


@router.get("/health/ready", response_model=ReadyOut, status_code=status.HTTP_200_OK)
def ready(db: Session = Depends(get_db), queue: bool = Depends(queue_answers)) -> ReadyOut:
    """For a monitor outside the server, which reads the status and nothing else: 200 when
    the database and the queue both answer, 503 when either does not.

    ``/health`` above answers 200 whenever the API process runs, and says in its body how
    the database is; the container's own health check uses it, so that a database that is
    away for a moment does not mark the API as broken. This route is the one to watch.
    It does not ask the background worker: waiting for a worker's answer takes a second
    of every request, and anyone can call this route.
    """
    down: list[str] = []
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        down.append("the database")
    if not queue:
        down.append("the queue")
    if down:
        missing = " and ".join(down)
        logger.warning("Ready check got no answer from %s", missing)
        raise AppError(
            "not_ready",
            f"No answer from {missing}.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    return ReadyOut(status="ok")
