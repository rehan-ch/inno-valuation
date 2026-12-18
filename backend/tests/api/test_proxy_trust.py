"""A deployed API refuses to start unless it is told which proxy to trust.

The sign-in limit counts by the visitor's address. Behind the host's proxy that address
comes from a header, which uvicorn believes only from the addresses named in
``FORWARDED_ALLOW_IPS``.
"""

import pytest

from app import main
from app.core.settings import Environment, Settings

STRONG_KEY = "k" * 32
LIVE_ORIGIN = "https://app.example.com"


def _settings(environment: Environment, forwarded_allow_ips: str) -> Settings:
    deployed = environment in ("staging", "production")
    return Settings(
        _env_file=None,
        environment=environment,
        secret_key=STRONG_KEY,
        frontend_origin=LIVE_ORIGIN if deployed else "http://localhost:3000",
        file_storage_bucket="example-report-files" if deployed else "",
        forwarded_allow_ips=forwarded_allow_ips,
    )


@pytest.mark.parametrize("environment", ["staging", "production"])
@pytest.mark.parametrize("value", ["", "  ", ",", " , "])
def test_a_deployed_api_does_not_start_without_it(
    environment: Environment, value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unset, every visitor shares the proxy's address and the sign-in limit refuses
    everyone after 30 requests."""
    monkeypatch.setattr(main, "get_settings", lambda: _settings(environment, value))
    with pytest.raises(RuntimeError, match="FORWARDED_ALLOW_IPS must be set"):
        main.create_app()


@pytest.mark.parametrize(
    "value", ["*", "10.0.0.0/16, *", "0.0.0.0/0", "::/0", "10.0.0.0/16,0.0.0.0/0"]
)
def test_trusting_every_address_is_refused(value: str) -> None:
    """Then a visitor could send any address and never meet the sign-in limit."""
    with pytest.raises(RuntimeError, match="FORWARDED_ALLOW_IPS"):
        main.check_proxy_trust(_settings("production", value))


@pytest.mark.parametrize("value", ["load-balancer", "10.0.0.0/33", "10.0.0.0/16 10.1.0.0/16"])
def test_what_is_not_an_address_is_refused(value: str) -> None:
    """uvicorn would take it as a name that matches nothing, and trust no proxy."""
    with pytest.raises(RuntimeError, match="is not an address or a network"):
        main.check_proxy_trust(_settings("production", value))


@pytest.mark.parametrize(
    "value",
    ["10.0.0.0/16", "10.0.1.7", "10.0.0.0/16, 10.1.0.0/16", "fd00:ec2::/64", " 10.0.0.0/16 "],
)
def test_the_proxys_network_is_accepted(value: str, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings("production", value)
    main.check_proxy_trust(settings)
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    assert main.create_app().title == "InnoValuation API"


@pytest.mark.parametrize("environment", ["development", "test"])
def test_local_work_needs_none(environment: Environment) -> None:
    main.check_proxy_trust(_settings(environment, ""))
