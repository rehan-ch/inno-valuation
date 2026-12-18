"""Security headers on every response, and CORS for the frontend's address only (P8.02)."""

from collections.abc import Mapping

import pytest
from fastapi import Response
from fastapi.testclient import TestClient

from app import main
from app.core.settings import Environment, Settings, get_settings
from app.main import app

HEALTH = "/api/v1/health"
ME = "/api/v1/me"
CSP = "default-src 'none'; frame-ancestors 'none'"
STRONG_KEY = "k" * 32
LIVE_ORIGIN = "https://app.example.com"


def _client_for(environment: Environment, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    settings = Settings(
        _env_file=None,
        environment=environment,
        secret_key=STRONG_KEY,
        frontend_origin=LIVE_ORIGIN,
        file_storage_bucket="example-report-files",
        forwarded_allow_ips="10.0.0.0/16",
    )
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    return TestClient(main.create_app())


def _assert_locked_down(headers: Mapping[str, str]) -> None:
    assert headers.get("x-content-type-options") == "nosniff"
    assert headers.get("x-frame-options") == "DENY"
    assert headers.get("referrer-policy") == "no-referrer"
    assert headers.get("content-security-policy") == CSP


@pytest.mark.parametrize(
    ("method", "path", "status"),
    [
        ("GET", HEALTH, 200),
        ("GET", ME, 401),  # a refusal
        ("GET", "/api/v1/does-not-exist", 404),
        ("POST", HEALTH, 405),
        ("POST", "/api/v1/auth/sign-in", 422),  # a validation error
    ],
)
def test_every_kind_of_response_carries_the_headers(method: str, path: str, status: int) -> None:
    response = TestClient(app).request(method, path)
    assert response.status_code == status
    _assert_locked_down(response.headers)
    assert response.headers["cache-control"] == "no-store"


def test_a_cors_preflight_carries_the_headers() -> None:
    response = TestClient(app).options(
        ME,
        headers={
            "Origin": get_settings().frontend_origin,
            "Access-Control-Request-Method": "PATCH",
        },
    )
    assert response.status_code == 200
    _assert_locked_down(response.headers)


def test_plain_http_sites_do_not_ask_for_https() -> None:
    """Development and tests run on http://localhost: the header would lock a developer's
    browser out of every other local site."""
    assert "strict-transport-security" not in TestClient(app).get(HEALTH).headers


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_deployed_sites_ask_for_https(
    environment: Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    response = _client_for(environment, monkeypatch).get(HEALTH)
    assert response.status_code == 200
    assert response.headers["strict-transport-security"] == "max-age=31536000; includeSubDomains"
    _assert_locked_down(response.headers)


@pytest.mark.parametrize("path", ["/docs", "/redoc"])
def test_the_local_docs_pages_may_load_their_scripts(path: str) -> None:
    response = TestClient(app).get(path)
    assert response.status_code == 200
    assert "content-security-policy" not in response.headers
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"


@pytest.mark.parametrize("path", ["/docs", "/redoc"])
def test_a_deployed_site_has_no_exception_for_docs(
    path: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    response = _client_for("production", monkeypatch).get(path)
    assert response.status_code == 404
    _assert_locked_down(response.headers)


def test_a_route_may_set_its_own_cache_rule() -> None:
    test_app = main.create_app()

    @test_app.get("/own-cache-rule", response_class=Response, status_code=200, tags=["test"])
    def own_rule() -> Response:
        return Response(content=b"{}", headers={"Cache-Control": "private, max-age=60"})

    response = TestClient(test_app).get("/own-cache-rule")
    assert response.headers["cache-control"] == "private, max-age=60"
    _assert_locked_down(response.headers)


# CORS: the frontend's address and nothing else.


def test_cors_answers_the_frontend_address_only() -> None:
    client = TestClient(app)
    ours = client.get(HEALTH, headers={"Origin": get_settings().frontend_origin})
    assert ours.headers["access-control-allow-origin"] == get_settings().frontend_origin
    assert ours.headers["access-control-allow-credentials"] == "true"
    for origin in (
        "https://evil.example.com",
        "http://localhost:3001",
        "https://localhost:3000",
        "http://localhost:3000.evil.example.com",
        "null",
    ):
        other = client.get(HEALTH, headers={"Origin": origin})
        # Without this header a browser hands the answer to no script, whatever else
        # the response says.
        assert "access-control-allow-origin" not in other.headers, origin


def test_cors_never_answers_with_a_wildcard() -> None:
    response = TestClient(app).get(HEALTH, headers={"Origin": "https://evil.example.com"})
    assert "*" not in response.headers.get("access-control-allow-origin", "")


def test_a_preflight_from_another_address_is_refused() -> None:
    response = TestClient(app).options(
        ME,
        headers={
            "Origin": "https://evil.example.com",
            "Access-Control-Request-Method": "PATCH",
        },
    )
    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_a_deployed_site_allows_its_own_frontend_address(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client_for("production", monkeypatch)
    ours = client.get(HEALTH, headers={"Origin": LIVE_ORIGIN})
    assert ours.headers["access-control-allow-origin"] == LIVE_ORIGIN
    local = client.get(HEALTH, headers={"Origin": "http://localhost:3000"})
    assert "access-control-allow-origin" not in local.headers
