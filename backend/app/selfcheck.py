"""``python -m app.selfcheck``: can this installation do its job? (P8.04)

Run while the Docker image is built, so that an image missing a file fails the build and
not a client's first request. It needs no database, no Redis and no network:

- the question set loads, with the method's 12 dimensions in book order, 5 questions each,
  and the bands and levels of the scoring spec at their boundaries; older versions beside
  it are listed, so an image that dropped one shows it;
- every AI touchpoint the worker can run has its settings and its prompt, and every file
  the prompt includes, at any depth, is there;
- the PDF libraries and the report's own fonts are there, proven by drawing a page;
- the store for report files can be built: the AWS SDK and its description of S3 are there.

Prints one line per check and exits 0, or says what is missing and exits 1.
"""
# ruff: noqa: T201 (a command-line tool: it prints)

import sys
from collections.abc import Callable

# Scoring spec 1: the dimensions in book order.
BOOK_ORDER = (
    "customer_journey",
    "brand_magnetism",
    "channel_navigation",
    "service_excellence",
    "product_evolution",
    "operational_efficiency",
    "organizational_agility",
    "collaborative_synergy",
    "value_creation_engine",
    "sustainable_future",
    "data_intelligence",
    "financial_imperative",
)
QUESTIONS = 60
# Scoring spec 2.4 and 11: each total on either side of a band boundary.
BANDS = (
    (99, "Beginner"),
    (100, "Emerging Innovator"),
    (174, "Emerging Innovator"),
    (175, "Building Blocks"),
    (249, "Building Blocks"),
    (250, "Innovation Champion"),
)
# Scoring spec 3.1: each score on either side of a level boundary.
LEVELS = (
    (3, "Continuous Improvement"),
    (4, "Innovation"),
    (6, "Innovation"),
    (7, "Invention"),
)


def _question_set() -> str:
    from app.scoring.iq import iq_level  # noqa: PLC0415
    from app.scoring.question_set import (  # noqa: PLC0415
        QUESTION_SET,
        default_question_set_path,
        load_registry,
    )
    from app.scoring.readiness import readiness_band  # noqa: PLC0415

    if QUESTION_SET.dimension_keys != BOOK_ORDER:
        raise RuntimeError(f"dimensions {QUESTION_SET.dimension_keys}, not the book's")
    questions = len(QUESTION_SET.all_question_ids())
    if questions != QUESTIONS:
        raise RuntimeError(f"{questions} questions")
    for total, name in BANDS:
        if (found := readiness_band(total).name) != name:
            raise RuntimeError(f"a total of {total} is {found!r}, not {name!r}")
    for score, name in LEVELS:
        if (found := iq_level(score).name) != name:
            raise RuntimeError(f"a score of {score} is {found!r}, not {name!r}")
    versions = ", ".join(str(v) for v in sorted(load_registry()))
    return (
        f"{len(BOOK_ORDER)} dimensions in book order, {questions} questions, bands and "
        f"levels as specified; versions {versions} ({default_question_set_path()})"
    )


def _includes(name: str, seen: set[str]) -> None:
    """Open ``name`` and every file it includes, at any depth (FileNotFoundError if not)."""
    from app.ai.prompting import _INCLUDE, PROMPTS_DIR  # noqa: PLC0415

    if name in seen:
        return
    seen.add(name)
    for included in _INCLUDE.findall((PROMPTS_DIR / name).read_text(encoding="utf-8")):
        _includes(included, seen)


def _ai() -> str:
    from app.ai.config import get_ai_config  # noqa: PLC0415
    from app.ai.prompting import prompt_version  # noqa: PLC0415
    from app.ai.touchpoints import SPECS  # noqa: PLC0415

    config = get_ai_config()
    files: set[str] = set()
    for key in SPECS:
        settings = config.touchpoint(key)  # KeyError when ai.yml does not list it
        if config.price(settings.model) is None:
            raise RuntimeError(f"no price for {settings.model}")
        prompt_version(key)
        _includes(f"{key}.md", files)
    return f"{len(SPECS)} touchpoints with settings and prompts, {len(files)} prompt files"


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


def _files() -> str:
    import boto3  # noqa: PLC0415

    from app.core.storage import S3FileStorage  # noqa: PLC0415

    # Building a client reads the SDK's own files and reaches nothing. The region and the
    # key are only so that it asks the machine for neither.
    client = boto3.client(
        "s3",
        region_name="us-east-1",
        aws_access_key_id="selfcheck",
        aws_secret_access_key="selfcheck",  # noqa: S106 (not a key)
    )
    storage = S3FileStorage("selfcheck", client)
    missing = [
        operation
        for operation in ("put_object", "get_object", "delete_object")
        if not hasattr(storage.client, operation)
    ]
    if missing:
        raise RuntimeError(f"the S3 client has no {', '.join(missing)}")
    return "the S3 store for report files can be built"


CHECKS: tuple[tuple[str, Callable[[], str]], ...] = (
    ("question set", _question_set),
    ("AI", _ai),
    ("PDF", _pdf),
    ("files", _files),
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
