"""``python -m app.selfcheck``: can this installation do its job? (P8.04)

Run while the Docker image is built, so that an image missing a file fails the build and
not a client's first request. It needs no database, no Redis and no network:

- the question set loads, with the method's 12 dimensions of 5 questions each;
- every AI touchpoint the worker can run has its settings and its prompt, includes and all;
- the PDF libraries and the report's own fonts are there, proven by drawing a page.

Prints one line per check and exits 0, or says what is missing and exits 1.
"""
# ruff: noqa: T201 (a command-line tool: it prints)

import sys
from collections.abc import Callable

DIMENSIONS = 12
QUESTIONS = 60


def _question_set() -> str:
    from app.scoring.question_set import (  # noqa: PLC0415
        QUESTION_SET,
        default_question_set_path,
    )

    dimensions = len(QUESTION_SET.dimension_keys)
    questions = len(QUESTION_SET.all_question_ids())
    if (dimensions, questions) != (DIMENSIONS, QUESTIONS):
        raise RuntimeError(f"{dimensions} dimensions and {questions} questions")
    return (
        f"{dimensions} dimensions, {questions} questions, version {QUESTION_SET.version} "
        f"({default_question_set_path()})"
    )


def _ai() -> str:
    from app.ai.config import get_ai_config  # noqa: PLC0415
    from app.ai.prompting import template_digest  # noqa: PLC0415
    from app.ai.touchpoints import SPECS  # noqa: PLC0415

    config = get_ai_config()
    for key in SPECS:
        settings = config.touchpoint(key)  # KeyError when ai.yml does not list it
        if config.price(settings.model) is None:
            raise RuntimeError(f"no price for {settings.model}")
        template_digest(key)  # reads the prompt and everything it includes
    return f"{len(SPECS)} touchpoints with settings and prompts"


def _pdf() -> str:
    import weasyprint  # noqa: PLC0415

    from app.reports.render import REPORTS_DIR, TEMPLATE_DIR  # noqa: PLC0415

    fonts = sorted(path.name for path in (REPORTS_DIR / "fonts").glob("*.ttf"))
    if not fonts:
        raise RuntimeError(f"no fonts in {REPORTS_DIR / 'fonts'}")
    if not (TEMPLATE_DIR / "report.html").is_file():
        raise RuntimeError(f"no report.html in {TEMPLATE_DIR}")
    pdf = weasyprint.HTML(string="<p>InnoValuation</p>").write_pdf()
    if not pdf or not pdf.startswith(b"%PDF"):
        raise RuntimeError("the page was not drawn")
    return f"a page drawn, {len(fonts)} report fonts and the report template found"


CHECKS: tuple[tuple[str, Callable[[], str]], ...] = (
    ("question set", _question_set),
    ("AI", _ai),
    ("PDF", _pdf),
)


def main() -> int:
    failed = 0
    for name, check in CHECKS:
        try:
            print(f"ok    {name}: {check()}")
        except Exception as error:
            failed += 1
            print(f"FAIL  {name}: {type(error).__name__}: {error}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
