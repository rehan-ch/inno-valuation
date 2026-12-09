"""The log privacy audit (P8.02): no idea text, answer note or other client text in a log.

Three parts:

1. whole flows over HTTP with marker text in every free-text field, every logger captured
   at DEBUG, and no marker allowed in any record;
2. the failure paths, where the risk really is: database and validation errors quote the
   data they failed on, and must be logged without it;
3. a reading of the source: no log call may pass a value whose name says it is client text.
"""

import ast
import asyncio
import logging
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.exceptions import ResponseValidationError
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session
from starlette.types import Message, Receive, Scope, Send

import app as app_package
from app.ai import client as ai_client
from app.ai.client import override_ai_client
from app.core import log_privacy
from app.core.deps import get_db
from app.core.errors import ResponseBrokenError, UnhandledErrorMiddleware
from app.core.log_privacy import carries_data, chain, describe, format_private, log_exception
from app.db.session import engine
from app.jobs.celery_app import PrivateTask, TaskFailedError, celery_app
from app.main import create_app
from app.models import Membership
from app.models.enums import MembershipRole
from tests.ai.support import RecordedAiClient
from tests.api.flows import (
    IDEAS,
    KEYS,
    QUESTION_IDS,
    READINESS,
    add_idea,
    all_answers,
    as_user,
    confirm,
    propose,
)
from tests.api.helpers import csrf, member

UseAi = Callable[..., RecordedAiClient]

APP = Path(app_package.__file__).resolve().parent
# Text no log line may ever contain. Each marker goes into a different kind of field.
IDEA_MARK = "ZZIDEATEXT-7f3a"
NOTE_MARK = "ZZANSWERNOTE-91c2"
REVIEW_MARK = "ZZREVIEWNOTE-5d8e"
SECRET = "ZZSECRET-idea-text-4b1f"
MARKS = (IDEA_MARK, NOTE_MARK, REVIEW_MARK, SECRET)


def _everything_logged(caplog: pytest.LogCaptureFixture) -> str:
    """Every captured record as a handler would write it: message, arguments, traceback."""
    formatter = logging.Formatter("%(name)s %(levelname)s %(message)s")
    return "\n".join(formatter.format(record) for record in caplog.records)


def _assert_no_marks(logged: str) -> None:
    for mark in MARKS:
        assert mark not in logged, f"{mark} reached the logs"


# 1. Whole flows


def test_whole_flows_log_no_client_text(
    client: TestClient, use_ai: UseAi, caplog: pytest.LogCaptureFixture
) -> None:
    owner, org = member(MembershipRole.OWNER)
    as_user(client, owner, org)
    with caplog.at_level(logging.DEBUG):
        # Readiness: answers, a note on every agreed answer, the final result.
        started = client.post(f"{READINESS}/assessments", headers=csrf(client))
        assert started.status_code == 201, started.text
        assessment_id = started.json()["id"]
        base = f"{READINESS}/assessments/{assessment_id}"
        notes = dict.fromkeys(QUESTION_IDS, f"{NOTE_MARK} we agreed after a long talk")
        for method, path, body in (
            ("PATCH", "my-answers", {"answers": all_answers(3)}),
            ("POST", "my-answers/submit", None),
            ("POST", "consensus/begin", None),
            ("PATCH", "consensus", {"answers": all_answers(3), "notes": notes}),
            ("POST", "finalise", None),
        ):
            done = client.request(method, f"{base}/{path}", json=body, headers=csrf(client))
            assert done.status_code == 200, done.text

        # An idea whose every text field carries the marker, scored and confirmed.
        idea_id = add_idea(
            client,
            title=f"{IDEA_MARK} title",
            summary=f"{IDEA_MARK} summary",
            problem=f"{IDEA_MARK} problem",
            target_market=f"{IDEA_MARK} market",
            uniqueness=f"{IDEA_MARK} uniqueness",
            team=f"{IDEA_MARK} team",
            risks=f"{IDEA_MARK} risks",
        )
        iq_assessment_id = propose(client, use_ai, idea_id)
        confirm(
            client,
            idea_id,
            iq_assessment_id,
            notes=dict.fromkeys(KEYS, f"{REVIEW_MARK} the owner's own view"),
        )
        override_ai_client(None)  # the recorded proposal is used up; the stand-in answers now

        # The AI is asked about a question, the readiness result and the idea's scores
        # (the offline stand-in answers), and a PDF of each result is drawn.
        asked = client.post(
            f"{READINESS}/questions/customer_journey_2/explanation", headers=csrf(client)
        )
        assert asked.status_code in {200, 202}, asked.text
        for url in (
            f"{base}/advice",
            f"{IDEAS}/{idea_id}/assessments/{iq_assessment_id}/advice",
        ):
            advised = client.post(url, json={}, headers=csrf(client))
            assert advised.status_code == 200, advised.text
        for url in (
            f"{base}/reports",
            f"{IDEAS}/{idea_id}/assessments/{iq_assessment_id}/reports",
        ):
            drawn = client.post(url, headers=csrf(client))
            assert drawn.status_code == 200, drawn.text

        # A request the API refuses: the marker is in the rejected body.
        refused = client.post(
            IDEAS, json={"title": f"{IDEA_MARK} " + "x" * 5000}, headers=csrf(client)
        )
        assert refused.status_code == 422
        assert IDEA_MARK not in refused.text

    logged = _everything_logged(caplog)
    # The capture is real: the AI runs above were logged, by id.
    assert "AI run" in logged
    assert logged.count("\n") > 10
    _assert_no_marks(logged)


# 2. Failure paths


class _Idea(BaseModel):
    title: str
    score: int


def _validation_error() -> ValidationError:
    try:
        _Idea.model_validate({"title": SECRET, "score": SECRET})
    except ValidationError as error:
        return error
    raise AssertionError("the model accepted it")


def test_a_validation_error_is_described_without_its_input() -> None:
    error = _validation_error()
    assert SECRET in str(error)  # why this module exists
    said = describe(error)
    assert SECRET not in said
    assert said == "1 problem(s) in _Idea: score (int_parsing)"


def test_a_database_error_is_described_without_the_failing_row(db: Session) -> None:
    """Postgres prints the whole failing row; only the error's kind and place are kept."""
    org_id = uuid.uuid4()
    with pytest.raises(IntegrityError) as caught:
        db.execute(
            text("INSERT INTO organisations (id, name, status) VALUES (:id, :name, NULL)"),
            {"id": org_id, "name": SECRET},
        )
    db.rollback()
    error = caught.value
    assert SECRET in str(error)  # "Failing row contains (..., ZZSECRET..., ...)"
    said = describe(error)
    assert SECRET not in said
    assert "sqlstate 23502" in said
    assert "table organisations" in said
    assert "column status" in said
    assert SECRET not in format_private(error)


def test_the_engine_never_prints_statement_parameters() -> None:
    assert engine.hide_parameters is True
    hidden = StatementError("boom", "SELECT :x", {"x": SECRET}, None, hide_parameters=True)
    assert SECRET not in str(hidden)


def test_what_led_to_a_database_error_is_named_but_not_quoted(db: Session) -> None:
    """SQLAlchemy wraps more than driver errors: a value an enum column refuses raises
    LookupError quoting it, wrapped in a StatementError."""
    with pytest.raises(StatementError) as caught:
        db.execute(select(Membership).where(Membership.role == SECRET))
    db.rollback()
    error = caught.value
    assert any(SECRET in str(link) for link in chain(error))  # why this test exists
    private = format_private(error)
    assert SECRET not in private
    assert "LookupError: (message withheld: it led to a data error)" in private


def _wrapped() -> None:
    try:
        raise _validation_error()
    except ValidationError as inner:
        raise RuntimeError("could not build the reply") from inner


def _full() -> None:
    raise RuntimeError("the disk is full")


def test_a_cause_is_looked_at_too() -> None:
    with pytest.raises(RuntimeError) as caught:
        _wrapped()
    outer = caught.value
    assert carries_data(outer)
    assert [type(link).__name__ for link in chain(outer)] == ["ValidationError", "RuntimeError"]
    private = format_private(outer)
    assert SECRET not in private
    assert "RuntimeError: could not build the reply" in private
    assert "test_log_privacy.py" in private  # the stack is kept


def test_ordinary_errors_are_logged_as_before(caplog: pytest.LogCaptureFixture) -> None:
    logger = logging.getLogger("tests.privacy")
    with caplog.at_level(logging.ERROR):
        try:
            _full()
        except RuntimeError:
            log_exception(logger, "Report %s could not be stored", "r1")
    (record,) = caplog.records
    assert record.exc_info is not None
    assert "the disk is full" in _everything_logged(caplog)
    assert not carries_data(RuntimeError("x"))


@pytest.fixture
def failing_client(db: Session) -> Iterator[TestClient]:
    """The real app plus routes that fail in each data-quoting way."""
    test_app: FastAPI = create_app()
    test_app.dependency_overrides[get_db] = lambda: db

    class _Out(BaseModel):
        score: int

    @test_app.get("/fail/validation", response_model=_Out, status_code=200, tags=["test"])
    def fail_validation() -> _Out:
        raise _validation_error()

    @test_app.get("/fail/response", response_model=_Out, status_code=200, tags=["test"])
    def fail_response() -> Any:
        return {"score": SECRET}

    @test_app.get("/fail/database", response_model=_Out, status_code=200, tags=["test"])
    def fail_database() -> _Out:
        db.execute(
            text("INSERT INTO organisations (id, name, status) VALUES (:id, :name, NULL)"),
            {"id": uuid.uuid4(), "name": SECRET},
        )
        return _Out(score=1)

    with TestClient(test_app, raise_server_exceptions=False) as c:
        yield c


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        ("/fail/validation", "ValidationError"),
        ("/fail/response", ResponseValidationError.__name__),
        ("/fail/database", "IntegrityError"),
    ],
)
def test_an_unexpected_error_in_a_request_is_logged_without_its_data(
    failing_client: TestClient,
    db: Session,
    caplog: pytest.LogCaptureFixture,
    path: str,
    kind: str,
) -> None:
    with caplog.at_level(logging.DEBUG):
        response = failing_client.get(path)
    db.rollback()
    assert response.status_code == 500
    assert response.json() == {
        "error": {"code": "internal_error", "message": "Something went wrong."}
    }
    logged = _everything_logged(caplog)
    assert f"Unhandled error on GET {path}" in logged
    assert kind in logged
    assert "Traceback (most recent call last)" in logged  # still enough to find the fault
    _assert_no_marks(logged)
    assert not [record for record in caplog.records if record.exc_info]


def test_an_error_after_the_response_began_is_handed_on_without_its_data(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Nothing can be sent to the visitor any more, so the server gets the error and logs
    it. It must be one that says nothing."""

    async def breaks_midway(scope: Scope, receive: Receive, send: Send) -> None:
        await send({"type": "http.response.start", "status": 200, "headers": []})
        raise _validation_error()

    async def receive() -> Message:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Message) -> None:
        return None

    scope: Scope = {"type": "http", "method": "GET", "path": "/stream", "headers": []}
    with caplog.at_level(logging.DEBUG), pytest.raises(ResponseBrokenError) as raised:
        asyncio.run(UnhandledErrorMiddleware(breaks_midway)(scope, receive, send))
    assert str(raised.value) == "ValidationError"
    assert raised.value.__cause__ is None
    assert raised.value.__suppress_context__
    logged = _everything_logged(caplog)
    assert "Error after the response began on GET /stream" in logged
    _assert_no_marks(logged)


def test_a_failing_task_cannot_carry_data_into_the_workers_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    @celery_app.task(name=f"tests.fails_with_data.{uuid.uuid4().hex}")
    def fails_with_data() -> str:
        raise _validation_error()

    assert isinstance(fails_with_data, PrivateTask)
    with caplog.at_level(logging.DEBUG), pytest.raises(TaskFailedError) as raised:
        fails_with_data.delay()
    # What Celery would log for the failure: the error it was handed, and its causes.
    assert SECRET not in str(raised.value)
    assert SECRET not in repr(raised.value)
    assert raised.value.__cause__ is None
    assert raised.value.__suppress_context__
    logged = _everything_logged(caplog)
    assert "failed" in logged
    assert "ValidationError" in logged
    _assert_no_marks(logged)


def test_other_task_errors_pass_through_unchanged() -> None:
    @celery_app.task(name=f"tests.fails_plainly.{uuid.uuid4().hex}")
    def fails_plainly() -> str:
        raise KeyError("report")

    with pytest.raises(KeyError):
        fails_plainly.delay()


def test_every_task_is_a_private_task() -> None:
    ours = {name: task for name, task in celery_app.tasks.items() if not name.startswith("celery.")}
    assert len(ours) >= 6
    for name, task in ours.items():
        assert isinstance(task, PrivateTask), name


def test_a_finished_task_is_logged_without_what_it_returned() -> None:
    from celery.app import trace  # noqa: PLC0415

    assert celery_app.main == "innovaluation"  # the module that changes the line is loaded
    assert "return_value" not in trace.LOG_SUCCESS


def test_the_loggers_quieted_are_the_ones_the_sdk_uses() -> None:
    from anthropic._utils import _logs  # noqa: PLC0415 (the SDK's own logger objects)

    for sdk_logger in (_logs.logger, _logs.httpx_logger):
        assert sdk_logger.name in ai_client.SDK_LOGGERS, sdk_logger.name


def test_the_ai_sdk_never_logs_requests() -> None:
    """The SDK logs whole requests, prompts included, at DEBUG."""
    loggers = [logging.getLogger(name) for name in ai_client.SDK_LOGGERS]
    before = [logger.level for logger in loggers]
    try:
        for logger in loggers:
            logger.setLevel(logging.DEBUG)
        ai_client.quiet_sdk_logging()
        for logger in loggers:
            assert not logger.isEnabledFor(logging.DEBUG), logger.name
            assert not logger.isEnabledFor(logging.INFO), logger.name
            assert logger.isEnabledFor(logging.WARNING), logger.name
    finally:
        for logger, level in zip(loggers, before, strict=True):
            logger.setLevel(level)


# 3. Reading the source

LOG_METHODS = frozenset({"debug", "info", "warning", "error", "exception", "critical", "log"})
# A value with one of these names is, or may hold, text a client wrote or the AI wrote
# about it. None may be handed to a log call.
CLIENT_TEXT_NAMES = frozenset(
    {
        "answer", "answers", "body", "content", "description", "idea", "note", "notes",
        "output", "payload", "problem", "prompt", "raw", "reply", "response_json",
        "response_raw", "risks", "snapshot", "summary", "system_prompt", "target_market",
        "team", "text", "title", "uniqueness", "user_prompt",
    }
)  # fmt: skip
# Files the reading skips, and why.
SKIPPED = {
    # A command-line tool for developers: it prints, it does not log.
    "dev/seed_demo.py",
    # The helper the others call: it passes their message and arguments on.
    "core/log_privacy.py",
    # A command-line tool run while the image is built: it prints what it checked.
    "selfcheck.py",
}


def _is_log_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    callee = node.func
    if isinstance(callee, ast.Name):
        return callee.id == "log_exception"
    return (
        isinstance(callee, ast.Attribute)
        and callee.attr in LOG_METHODS
        and isinstance(callee.value, ast.Name)
        and callee.value.id in {"logger", "logging", "log"}
    )


def _names(node: ast.AST) -> set[str]:
    """Every variable and attribute name used inside ``node``."""
    found: set[str] = set()
    for part in ast.walk(node):
        if isinstance(part, ast.Name):
            found.add(part.id)
        elif isinstance(part, ast.Attribute):
            found.add(part.attr)
    return found


def _sources() -> Iterator[tuple[str, ast.AST]]:
    for path in sorted(APP.rglob("*.py")):
        relative = str(path.relative_to(APP))
        if relative not in SKIPPED:
            yield relative, ast.parse(path.read_text(encoding="utf-8"))


def test_no_log_call_is_handed_client_text() -> None:
    calls = 0
    hands_over_text: list[str] = []
    builds_its_message: list[str] = []
    for relative, tree in _sources():
        for call in ast.walk(tree):
            if not _is_log_call(call):
                continue
            assert isinstance(call, ast.Call)
            calls += 1
            where = f"{relative}:{call.lineno}"
            # log_exception(logger, "message", ...) takes the logger first.
            helper = isinstance(call.func, ast.Name)
            message, *values = call.args[1:] if helper else call.args
            values += [keyword.value for keyword in call.keywords]
            used: set[str] = set()
            for value in values:
                used |= _names(value)
            bad = sorted(used & CLIENT_TEXT_NAMES)
            if bad:
                hands_over_text.append(f"{where} logs {', '.join(bad)}")
            # The message is a fixed text; values go in as arguments, never by f-string.
            if not (isinstance(message, ast.Constant) and isinstance(message.value, str)):
                builds_its_message.append(where)
    assert calls > 30, "too few log calls found to be reading the right place"
    assert hands_over_text == []
    assert builds_its_message == []


def test_nothing_else_in_the_app_writes_output() -> None:
    """A ``print`` would go around every rule above."""
    found = [
        f"{relative}:{node.lineno}"
        for relative, tree in _sources()
        # Command-line tools: one prints the schema, the other fixed text and no data.
        if relative not in {"openapi_dump.py", "platform_admins.py"}
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in {"print", "pprint"}
    ]
    assert found == []
    assert log_privacy.DATA_ERRORS  # the module the failure paths rely on is in use
