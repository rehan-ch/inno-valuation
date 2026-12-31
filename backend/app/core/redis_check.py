"""Does Redis answer? Asked by the ready check (``/api/v1/health/ready``) and by the admin
panel's health page."""

import redis


def redis_answers(url: str, timeout: float) -> bool:
    """One ping on a connection of its own, closed again; ``timeout`` (seconds) covers the
    connecting and the answer, so a caller never waits long on a Redis that is away."""
    try:
        client = redis.Redis.from_url(url, socket_timeout=timeout, socket_connect_timeout=timeout)
        try:
            client.ping()
        finally:
            client.close()
    except redis.RedisError:
        return False
    return True
