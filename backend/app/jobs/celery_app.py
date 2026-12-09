"""Celery application. Every AI call, PDF render and email send runs as a task here."""

import logging
from datetime import timedelta
from typing import Any

from celery import Celery, Task
from celery.app import trace

from app.core.log_privacy import carries_data, format_private
from app.core.settings import get_settings

logger = logging.getLogger(__name__)

settings = get_settings()

RESULT_EXPIRES = timedelta(hours=1)


class TaskFailedError(RuntimeError):
    """Stands in for a task's error whose own message would quote client data."""


class PrivateTask(Task):  # type: ignore[type-arg]
    """The base of every task: an unexpected error cannot carry client text into the
    worker's log.

    Celery logs a failed task with the exception's message and traceback. A database or
    validation error quotes the data it failed on (see ``app.core.log_privacy``), so such
    an error is logged here without its values and replaced by one that names only its
    kind. Every other error leaves the task unchanged, retries included.
    """

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        try:
            return super().__call__(*args, **kwargs)
        except Exception as error:
            if not carries_data(error):
                raise
            logger.error("Task %s failed\n%s", self.name, format_private(error))  # noqa: TRY400
            raise TaskFailedError(
                f"{type(error).__name__} in {self.name}; see the log line before this one."
            ) from None


# A worker logs every finished task with its return value. Tasks return a status word, but
# the line is not where a value should be relied on to stay harmless: it is left out.
trace.LOG_SUCCESS = "Task %(name)s[%(id)s] succeeded in %(runtime)ss"

celery_app = Celery(
    "innovaluation",
    task_cls=PrivateTask,
    broker=settings.redis_url,
    backend=settings.redis_url,
    include=[
        "app.jobs.tasks.ping",
        "app.jobs.tasks.emails",
        "app.jobs.tasks.ai",
        "app.jobs.tasks.reports",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    # acks_late (plus reject_on_worker_lost) means a task can be delivered more than once,
    # for example after a worker crash. Every task must therefore be idempotent.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    # Tasks return a status word, never client text; Redis keeps it for one hour only.
    # Durable outputs live in Postgres (AiRun and friends), never in the result backend.
    result_expires=RESULT_EXPIRES,
    task_always_eager=settings.is_test,
    task_eager_propagates=settings.is_test,
)
