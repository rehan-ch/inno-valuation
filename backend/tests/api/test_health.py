from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.api.v1 import health
from app.api.v1.health import queue_answers
from app.core.deps import get_db
from app.core.settings import get_settings
from app.main import app


def test_health_ok(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert isinstance(body["version"], str)
    assert body["version"]


class _BrokenSession:
    def execute(self, *args: Any, **kwargs: Any) -> None:
        raise OperationalError("SELECT 1", {}, Exception("down"))


def test_health_reports_database_error() -> None:
    def _broken() -> Iterator[_BrokenSession]:
        yield _BrokenSession()

    app.dependency_overrides[get_db] = _broken
    try:
        response = TestClient(app).get("/api/v1/health")
    finally:
        app.dependency_overrides.pop(get_db, None)
    assert response.status_code == 200
    assert response.json()["database"] == "error"


# The ready check: what a monitor outside the server watches. It reads only the status.

READY = "/api/v1/health/ready"


def _queue(up: bool) -> Iterator[None]:
    app.dependency_overrides[queue_answers] = lambda: up
    try:
        yield
    finally:
        app.dependency_overrides.pop(queue_answers, None)


@pytest.fixture
def queue_up() -> Iterator[None]:
    yield from _queue(up=True)


@pytest.fixture
def queue_down() -> Iterator[None]:
    yield from _queue(up=False)


@pytest.fixture
def database_down() -> Iterator[None]:
    def _broken() -> Iterator[_BrokenSession]:
        yield _BrokenSession()

    app.dependency_overrides[get_db] = _broken
    try:
        yield
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.mark.usefixtures("queue_up")
def test_ready_when_the_database_and_the_queue_answer(client: TestClient) -> None:
    response = client.get(READY)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    # A monitor must never be shown an answer kept from an earlier request.
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.usefixtures("queue_up", "database_down")
def test_not_ready_without_the_database(caplog: pytest.LogCaptureFixture) -> None:
    response = TestClient(app).get(READY)
    assert response.status_code == 503
    assert response.json() == {
        "error": {"code": "not_ready", "message": "No answer from the database."}
    }
    assert "Ready check got no answer from the database" in caplog.text
    # The plain health route still answers 200: the container's own check relies on it.
    assert TestClient(app).get("/api/v1/health").status_code == 200


@pytest.mark.usefixtures("queue_down")
def test_not_ready_without_the_queue(client: TestClient) -> None:
    response = client.get(READY)
    assert response.status_code == 503
    assert response.json()["error"] == {
        "code": "not_ready",
        "message": "No answer from the queue.",
    }


@pytest.mark.usefixtures("queue_down", "database_down")
def test_not_ready_names_everything_that_is_away() -> None:
    response = TestClient(app).get(READY)
    assert response.status_code == 503
    assert response.json()["error"]["message"] == "No answer from the database and the queue."


@pytest.mark.usefixtures("queue_up")
def test_ready_needs_no_sign_in_and_takes_only_get(client: TestClient) -> None:
    client.cookies.clear()
    assert client.get(READY).status_code == 200
    assert client.post(READY).status_code == 405


def test_the_queue_is_asked_at_the_address_in_the_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[tuple[str, float]] = []

    def _answers(url: str, timeout: float) -> bool:
        asked.append((url, timeout))
        return True

    monkeypatch.setattr(health, "redis_answers", _answers)
    assert health.queue_answers() is True
    assert asked == [(get_settings().redis_url, health.READY_TIMEOUT_SECONDS)]
    assert health.READY_TIMEOUT_SECONDS <= 2  # anyone can call the route: never wait long
