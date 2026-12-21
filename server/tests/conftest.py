"""Pytest fixtures backed by the real PostgreSQL delogs_db database."""

import uuid
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_engine
from app.main import app
from app.models.project import Project
from app.models.user import User


@pytest.fixture(scope="session")
def client() -> Generator[TestClient, None, None]:
    """Provide a FastAPI TestClient wired to the real application."""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    """Provide a real PostgreSQL SQLAlchemy session for test assertions."""
    engine = get_engine()
    if engine is None:
        pytest.fail("DATABASE_URL is not configured; PostgreSQL is required for tests.")

    with Session(engine) as session:
        yield session


@pytest.fixture()
def test_project(db_session: Session) -> Generator[Project, None, None]:
    """Create a temporary user and project in PostgreSQL and clean them up afterward."""
    user = User(
        id=uuid.uuid4(),
        email=f"pytest-{uuid.uuid4().hex}@delogs.local",
        hashed_password="not-a-real-auth-hash",
    )
    project = Project(
        id=uuid.uuid4(),
        name="Pytest Log Ingestion Service",
        description="Temporary project created by automated tests.",
        owner_id=user.id,
    )
    db_session.add(user)
    db_session.add(project)
    db_session.commit()
    db_session.refresh(project)

    try:
        yield project
    finally:
        existing_user = db_session.execute(
            select(User).where(User.id == user.id)
        ).scalar_one_or_none()
        if existing_user is not None:
            db_session.delete(existing_user)
            db_session.commit()


@pytest.fixture()
def second_project(db_session: Session) -> Generator[Project, None, None]:
    """Create a second isolated user and project for cross-project tests."""
    user = User(
        id=uuid.uuid4(),
        email=f"pytest-second-{uuid.uuid4().hex}@delogs.local",
        hashed_password="not-a-real-auth-hash",
    )
    project = Project(
        id=uuid.uuid4(),
        name="Pytest Second Service",
        description="Secondary temporary project for isolation tests.",
        owner_id=user.id,
    )
    db_session.add(user)
    db_session.add(project)
    db_session.commit()
    db_session.refresh(project)

    try:
        yield project
    finally:
        existing_user = db_session.execute(
            select(User).where(User.id == user.id)
        ).scalar_one_or_none()
        if existing_user is not None:
            db_session.delete(existing_user)
            db_session.commit()
