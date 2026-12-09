"""Keeping client text out of the logs (P8.02).

Log lines written by this application name records by id and use fixed wording; a test
(``tests/test_log_privacy.py``) reads every log call and runs whole flows to prove it. What
a log call cannot control is the text of an exception it reports. Three kinds of exception
quote the data they failed on:

- a database error: Postgres describes the failing row ("Failing row contains (...)",
  "Key (email)=(...) already exists"), and SQLAlchemy adds the statement's parameters.
  The driver's own error is the cause of SQLAlchemy's and says the same, so both count;
- a pydantic ``ValidationError``: every problem is printed with its ``input_value``;
- FastAPI's request and response validation errors: the same, for a whole body.

That data can be an idea's text, a team's answers or a note. So an unexpected error of
these kinds is logged through ``log_exception`` here: the same stack of files and lines,
but each such exception described by what went wrong and where (error codes, field
locations, constraint names), never by the values. Every other exception is logged as
usual, message and all.

The engine is also created with ``hide_parameters=True`` (``app/db/session.py``), which
removes the parameters wherever a database error is printed.
"""

import logging
import sys
import traceback
from typing import Final

import psycopg
from fastapi.exceptions import ValidationException
from pydantic_core import ValidationError
from sqlalchemy.exc import StatementError

# Exceptions whose message quotes the data they failed on.
DATA_ERRORS: Final = (StatementError, psycopg.Error, ValidationError, ValidationException)
# More problems than this in one error add nothing to a log line.
MAX_PROBLEMS: Final = 20


def chain(error: BaseException) -> list[BaseException]:
    """``error`` and what caused it, the way a traceback prints them: oldest first."""
    links: list[BaseException] = []
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        links.append(current)
        if current.__cause__ is not None:
            current = current.__cause__
        elif not current.__suppress_context__:
            current = current.__context__
        else:
            current = None
    return links[::-1]


def carries_data(error: BaseException) -> bool:
    """True when ``error``, or anything that led to it, quotes data in its message."""
    return any(isinstance(link, DATA_ERRORS) for link in chain(error))


def _locations(problems: list[dict[str, object]]) -> str:
    """'body.title (string_too_long); body.answers.r01 (int_parsing)': where and what kind,
    read from an error list without touching ``input``, ``ctx`` or ``msg``."""
    shown = []
    for problem in problems[:MAX_PROBLEMS]:
        loc = problem.get("loc")
        where = ".".join(str(part) for part in loc) if isinstance(loc, tuple | list) else ""
        shown.append(f"{where or 'value'} ({problem.get('type', 'unknown')})")
    extra = len(problems) - len(shown)
    return "; ".join(shown) + (f"; and {extra} more" if extra > 0 else "")


def describe(error: BaseException) -> str:
    """One line about ``error`` that holds no data. For an exception that is not one of
    ``DATA_ERRORS`` this is its own message."""
    if isinstance(error, ValidationError):
        problems: list[dict[str, object]] = [
            dict(problem)
            for problem in error.errors(
                include_url=False, include_context=False, include_input=False
            )
        ]
        return f"{error.error_count()} problem(s) in {error.title}: {_locations(problems)}"
    if isinstance(error, ValidationException):
        raw = error.errors()
        listed = [dict(p) for p in raw if isinstance(p, dict)]
        return f"{len(raw)} problem(s): {_locations(listed)}"
    if isinstance(error, StatementError):
        return _describe_driver_error(error.orig)
    if isinstance(error, psycopg.Error):
        return _describe_driver_error(error)
    return str(error)


def _describe_driver_error(original: BaseException | None) -> str:
    """The kind of a database error and where it struck: Postgres's error code and the
    table, column and constraint it names. Never its message or detail."""
    if original is None:
        return "no driver error"
    parts = [type(original).__name__]
    sqlstate = getattr(original, "sqlstate", None)
    if sqlstate:
        parts.append(f"sqlstate {sqlstate}")
    diagnostics = getattr(original, "diag", None)
    for label in ("table_name", "column_name", "constraint_name"):
        value = getattr(diagnostics, label, None)
        if value:
            parts.append(f"{label.removesuffix('_name')} {value}")
    return ", ".join(parts)


def format_private(error: BaseException) -> str:
    """The traceback of ``error`` and its causes with every data-quoting message replaced
    by ``describe``. Files, lines and source code are kept; a traceback holds no values.

    What led to a data error is named by its type only: SQLAlchemy wraps more than driver
    errors (a value an enum column refuses gives "'<the value>' is not among the defined
    enum values"), so the causes of one are treated as data too."""
    links = chain(error)
    last_data = max(
        (i for i, link in enumerate(links) if isinstance(link, DATA_ERRORS)), default=-1
    )
    blocks = []
    for i, link in enumerate(links):
        frames = "".join(traceback.format_tb(link.__traceback__))
        name = f"{type(link).__module__}.{type(link).__qualname__}"
        if isinstance(link, DATA_ERRORS):
            said = describe(link)
        elif i < last_data:
            said = "(message withheld: it led to a data error)"
        else:
            said = str(link)
        blocks.append(f"Traceback (most recent call last):\n{frames}{name}: {said}")
    return "\n\nwhich led to:\n\n".join(blocks)


def log_exception(
    logger: logging.Logger,
    message: str,
    *args: object,
    error: BaseException | None = None,
) -> None:
    """``logger.exception`` that cannot quote client data. Call it in an ``except`` block,
    or pass ``error``. Errors that quote no data are logged exactly as before."""
    caught = error if error is not None else sys.exc_info()[1]
    if caught is None:
        logger.error(message, *args)
    elif carries_data(caught):
        logger.error(message + "\n%s", *args, format_private(caught))
    else:
        logger.error(message, *args, exc_info=caught)
