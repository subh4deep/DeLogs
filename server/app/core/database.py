"""SQLAlchemy engine, session factory, and connectivity helpers."""

from collections.abc import Generator
from typing import Literal

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

DatabaseStatus = Literal["connected", "unavailable", "unconfigured"]

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine | None:
    """Return the SQLAlchemy engine, creating it lazily if DATABASE_URL is set."""
    global _engine, _session_factory

    if _engine is not None:
        return _engine

    settings = get_settings()
    if not settings.database_url:
        return None

    _engine = create_engine(
        settings.database_url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 3},
    )
    _session_factory = sessionmaker(
        bind=_engine,
        autocommit=False,
        autoflush=False,
    )
    return _engine


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a SQLAlchemy database session."""
    engine = get_engine()
    if engine is None or _session_factory is None:
        raise RuntimeError("DATABASE_URL is not configured.")

    session = _session_factory()
    try:
        yield session
    finally:
        session.close()


def check_database_status() -> DatabaseStatus:
    """Check whether PostgreSQL is configured and reachable."""
    engine = get_engine()
    if engine is None:
        return "unconfigured"

    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return "connected"
    except SQLAlchemyError:
        return "unavailable"


def dispose_engine() -> None:
    """Dispose the database engine pool on shutdown."""
    global _engine, _session_factory

    if _engine is not None:
        _engine.dispose()
        _engine = None
        _session_factory = None
