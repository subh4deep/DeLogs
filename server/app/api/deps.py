"""Shared FastAPI route dependencies."""

from collections.abc import Generator

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db


def get_db_session() -> Generator[Session, None, None]:
    """Wrap get_db() so an unconfigured database returns HTTP 503 cleanly."""
    try:
        gen = get_db()
        session = next(gen)
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not configured.",
        ) from exc

    try:
        yield session
    finally:
        try:
            next(gen)
        except StopIteration:
            pass
