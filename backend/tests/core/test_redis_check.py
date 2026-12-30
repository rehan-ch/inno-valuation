import pytest
import redis

from app.core.redis_check import redis_answers


def test_no_answer_where_nothing_listens() -> None:
    assert redis_answers("redis://127.0.0.1:1/0", timeout=0.5) is False  # port 1: nothing


class _Client:
    def __init__(self, *, fails: bool) -> None:
        self.fails = fails
        self.closed = False

    def ping(self) -> bool:
        if self.fails:
            raise redis.TimeoutError("no answer in time")
        return True

    def close(self) -> None:
        self.closed = True


@pytest.mark.parametrize("fails", [False, True])
def test_one_ping_with_the_timeout_and_the_connection_is_closed(
    monkeypatch: pytest.MonkeyPatch, fails: bool
) -> None:
    client = _Client(fails=fails)
    opened: list[tuple[str, dict[str, float]]] = []

    def _from_url(url: str, **options: float) -> _Client:
        opened.append((url, options))
        return client

    monkeypatch.setattr(redis.Redis, "from_url", _from_url)
    assert redis_answers("redis://queue:6379/0", timeout=1.0) is not fails
    assert opened == [
        ("redis://queue:6379/0", {"socket_timeout": 1.0, "socket_connect_timeout": 1.0})
    ]
    assert client.closed
