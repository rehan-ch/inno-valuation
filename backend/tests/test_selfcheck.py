"""The image's self-check (P8.04): it passes on the shipped files and fails on wrong ones."""

import shutil
from pathlib import Path

import pytest

from app import selfcheck
from app.ai import prompting


def test_passes_on_the_files_in_the_repository(capsys: pytest.CaptureFixture[str]) -> None:
    assert selfcheck.main() == 0
    out = capsys.readouterr().out
    assert "FAIL" not in out
    assert "12 dimensions in book order, 60 questions" in out
    assert "versions 1" in out
    assert "ok    files: the S3 store for report files can be built" in out


def test_fails_when_the_dimensions_are_not_in_book_order(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    swapped = (selfcheck.BOOK_ORDER[1], selfcheck.BOOK_ORDER[0], *selfcheck.BOOK_ORDER[2:])
    monkeypatch.setattr(selfcheck, "BOOK_ORDER", swapped)
    assert selfcheck.main() == 1
    assert "FAIL  question set: RuntimeError: dimensions" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("table", "wrong"),
    [("BANDS", ((249, "Innovation Champion"),)), ("LEVELS", ((7, "Innovation"),))],
)
def test_fails_when_a_boundary_is_not_the_spec_s(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    table: str,
    wrong: tuple[tuple[int, str], ...],
) -> None:
    monkeypatch.setattr(selfcheck, table, wrong)
    assert selfcheck.main() == 1
    assert "FAIL  question set: RuntimeError: a " in capsys.readouterr().out


def test_fails_when_an_included_prompt_file_is_missing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    prompts = tmp_path / "prompts"
    shutil.copytree(prompting.PROMPTS_DIR, prompts)
    (prompts / "_rules.md").unlink()  # included by every prompt, outside partials/
    monkeypatch.setattr(prompting, "PROMPTS_DIR", prompts)
    assert selfcheck.main() == 1
    assert "FAIL  AI: FileNotFoundError" in capsys.readouterr().out
