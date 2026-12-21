"""SQLAlchemy engine, session factory, and connectivity helpers."""

import logging
from collections.abc import Generator
from typing import Literal

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

logger = logging.getLogger(__name__)

DatabaseStatus = Literal["connected", "unavailable", "unconfigured"]

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def _validate_postgres_url(database_url: str) -> None:
    """Ensure DATABASE_URL uses PostgreSQL without logging credentials."""
    parsed = make_url(database_url)
    if parsed.get_backend_name() != "postgresql":
        raise ValueError("DATABASE_URL must use a PostgreSQL dialect.")


def get_engine() -> Engine | None:
    """Return the SQLAlchemy engine, creating it lazily if DATABASE_URL is set."""
    global _engine, _session_factory

    if _engine is not None:
        return _engine

    settings = get_settings()
    if not settings.database_url:
        return None

    _validate_postgres_url(settings.database_url)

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
    """Check whether PostgreSQL is configured and reachable using SELECT 1."""
    settings = get_settings()
    if not settings.database_url:
        return "unconfigured"

    try:
        engine = get_engine()
        if engine is None:
            return "unconfigured"

        with engine.connect() as connection:
            result = connection.execute(text("SELECT 1")).scalar()
        return "connected" if result == 1 else "unavailable"
    except (SQLAlchemyError, OSError, ValueError, ImportError) as exc:
        logger.warning("PostgreSQL connectivity check failed (%s).", type(exc).__name__)
        return "unavailable"


def dispose_engine() -> None:
    """Dispose the database engine pool on shutdown."""
    global _engine, _session_factory

    if _engine is not None:
        _engine.dispose()
        _engine = None
        _session_factory = None
