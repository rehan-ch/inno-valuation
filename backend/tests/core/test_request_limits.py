"""The ceiling on request bodies (P8.01): refused with 413 before anything is parsed."""

import asyncio
import json
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from starlette.types import Message, Receive, Scope, Send

from app.core.request_limits import MAX_BODY_BYTES, BodySizeLimitMiddleware
from app.main import app, create_app
from app.scoring.question_set import QUESTION_SET
from app.services.readiness import NOTE_MAX_LENGTH

ORIGIN = "http://localhost:3000"
TOO_LARGE = {"error": {"code": "payload_too_large", "message": "The request is too large."}}


class _Body(BaseModel):
    text: str


class _Out(BaseModel):
    length: int


@pytest.fixture(scope="module")
def calls() -> list[int]:
    return []


@pytest.fixture(scope="module")
def limited_client(calls: list[int]) -> Iterator[TestClient]:
    test_app: FastAPI = create_app()

    @test_app.post("/echo", response_model=_Out, status_code=200, tags=["test"])
    def echo(body: _Body) -> _Out:
        calls.append(len(body.text))
        return _Out(length=len(body.text))

    with TestClient(test_app, raise_server_exceptions=False) as c:
        yield c


def _json_of_size(size: int) -> bytes:
    """A valid JSON body for ``/echo`` of exactly ``size`` bytes."""
    frame = len(json.dumps({"text": ""}, separators=(",", ":")))
    return json.dumps({"text": "a" * (size - frame)}, separators=(",", ":")).encode()


def test_a_body_at_the_ceiling_is_accepted(limited_client: TestClient, calls: list[int]) -> None:
    body = _json_of_size(MAX_BODY_BYTES)
    assert len(body) == MAX_BODY_BYTES
    response = limited_client.post(
        "/echo", content=body, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 200, response.text
    assert calls[-1] == response.json()["length"]


def test_a_declared_size_above_the_ceiling_is_refused_unread(
    limited_client: TestClient, calls: list[int]
) -> None:
    before = len(calls)
    response = limited_client.post(
        "/echo",
        content=_json_of_size(MAX_BODY_BYTES + 1),
        headers={"Content-Type": "application/json", "Origin": ORIGIN},
    )
    assert response.status_code == 413
    assert response.json() == TOO_LARGE
    # Inside CORS, so the browser may read the refusal.
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert len(calls) == before


def test_a_body_sent_without_a_size_is_counted_as_it_arrives(
    limited_client: TestClient, calls: list[int]
) -> None:
    before = len(calls)
    body = _json_of_size(MAX_BODY_BYTES + 1)

    def chunks() -> Iterator[bytes]:
        for start in range(0, len(body), 64 * 1024):
            yield body[start : start + 64 * 1024]

    response = limited_client.post(
        "/echo", content=chunks(), headers={"Content-Type": "application/json", "Origin": ORIGIN}
    )
    assert "content-length" not in response.request.headers
    assert response.status_code == 413
    assert response.json() == TOO_LARGE
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert len(calls) == before


def test_chunks_are_added_up() -> None:
    """Straight at the middleware: three chunks, each under the ceiling, together over it."""
    read: list[int] = []

    async def reads_everything(scope: Scope, receive: Receive, send: Send) -> None:
        while True:
            message = await receive()
            read.append(len(message.get("body", b"")))
            if not message.get("more_body"):
                return

    sent: list[Message] = [
        {"type": "http.request", "body": b"x" * 4, "more_body": True},
        {"type": "http.request", "body": b"x" * 4, "more_body": True},
        {"type": "http.request", "body": b"x" * 4, "more_body": False},
    ]

    async def receive() -> Message:
        return sent.pop(0)

    async def send(message: Message) -> None:
        raise AssertionError("nothing is sent by this application")

    scope: Scope = {"type": "http", "method": "POST", "path": "/", "headers": []}
    limited = BodySizeLimitMiddleware(reads_everything, max_bytes=10)
    with pytest.raises(Exception, match="too large") as refused:
        asyncio.run(limited(scope, receive, send))
    assert getattr(refused.value, "status_code", None) == 413
    assert read == [4, 4]


def test_a_real_route_refuses_an_oversized_body_before_validating_it() -> None:
    response = TestClient(app).post(
        "/api/v1/auth/sign-in",
        json={"email": "a.acme@innovaluation.enterprises", "password": "p" * (MAX_BODY_BYTES + 1)},
    )
    assert response.status_code == 413
    assert response.json() == TOO_LARGE


def test_requests_without_a_body_pass() -> None:
    assert TestClient(app).get("/api/v1/health").status_code == 200


def test_the_largest_honest_request_fits() -> None:
    """A facilitator saving all 60 agreed answers, each with a note of the full length in
    the widest characters there are, as a browser sends them (UTF-8, not escaped)."""
    question_ids = QUESTION_SET.all_question_ids()
    body = json.dumps(
        {
            "answers": dict.fromkeys(question_ids, 5),
            "notes": dict.fromkeys(question_ids, "\N{GRINNING FACE}" * NOTE_MAX_LENGTH),
        },
        ensure_ascii=False,
    ).encode()
    assert len(body) < MAX_BODY_BYTES * 0.6
