"""The demo company (P8.03) is made by one command, on a developer's machine, and by
nothing else: no request, task or start-up of the application can create it."""

import ast
from pathlib import Path

import pytest

import app as app_package
from app.core.settings import Environment, Settings
from app.dev import seed_demo

APP = Path(app_package.__file__).resolve().parent
STRONG_KEY = "k" * 32
LOCAL_DATABASE = "postgresql+psycopg://u:p@localhost:5440/innovaluation"


def _refusal(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    *,
    environment: Environment,
    database_url: str = LOCAL_DATABASE,
) -> str:
    """Run the command with these settings. It must stop before it touches anything:
    every way into the database or the API is replaced by a failure."""
    settings = Settings(
        _env_file=None,
        environment=environment,
        secret_key=STRONG_KEY,
        # Development and test refuse a public site's address.
        frontend_origin=(
            "https://app.example.com"
            if environment in ("staging", "production")
            else "http://localhost:3000"
        ),
        file_storage_bucket="example-report-files",
        database_url=database_url,
    )

    def never(*args: object, **kwargs: object) -> None:
        raise AssertionError("the seed went on after it should have refused")

    monkeypatch.setattr(seed_demo, "get_settings", lambda: settings)
    monkeypatch.setattr(seed_demo, "SessionLocal", never)
    monkeypatch.setattr(seed_demo, "_accounts", never)
    monkeypatch.setattr(seed_demo, "_reset", never)
    monkeypatch.setattr(seed_demo, "Api", never)
    monkeypatch.setattr("sys.argv", ["seed_demo", "--reset"])
    assert seed_demo.main() == 1
    return capsys.readouterr().out


@pytest.mark.parametrize("environment", ["production", "staging", "test"])
def test_the_command_refuses_everywhere_but_development(
    environment: Environment,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    said = _refusal(monkeypatch, capsys, environment=environment)
    assert f"Refusing to seed: ENVIRONMENT is {environment}" in said


def test_the_command_refuses_a_database_that_is_not_on_this_machine(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Development settings pointed at a real database by mistake: still refused."""
    said = _refusal(
        monkeypatch,
        capsys,
        environment="development",
        database_url="postgresql+psycopg://u:p@db.example.com:5432/innovaluation",
    )
    assert "Refusing to seed: the database is on db.example.com" in said


def test_nothing_in_the_application_reaches_the_seed() -> None:
    """Read from the source: outside ``app/dev`` no module imports it, so no request, task
    or start-up can run it. The only way in is ``python -m app.dev.seed_demo``."""
    importers = []
    for path in sorted(APP.rglob("*.py")):
        relative = str(path.relative_to(APP))
        if relative.startswith("dev/"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]
            else:
                continue
            if any(name == "app.dev" or name.startswith("app.dev.") for name in names):
                importers.append(f"{relative}:{node.lineno}")
    assert importers == []
