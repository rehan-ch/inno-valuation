"""Sync SQLAlchemy engine (psycopg 3) and the per-request session dependency."""

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.settings import get_settings

engine = create_engine(
    get_settings().database_url,
    pool_pre_ping=True,
    connect_args={"connect_timeout": 5},
    # A database error is printed without the statement's parameters: they can be an
    # idea's text or a team's answers, and errors end up in the logs (app.core.log_privacy).
    hide_parameters=True,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """One session per request. Closed when the request ends."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
