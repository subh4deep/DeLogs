"""Business logic for managing project-scoped GitHub repository connections."""

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.github_repository import GitHubRepository
from app.models.project import Project
from app.schemas.github import (
    GitHubFileResponse,
    GitHubRepositoryConnectRequest,
    GitHubRepositoryUpdateRequest,
    GitHubTreeEntryResponse,
    GitHubTreeResponse,
)
from app.services.github import GitHubClient, GitHubValidationError, get_github_client
from app.services.github.path_utils import (
    ensure_within_root_path,
    normalize_and_validate_repo_path,
    validate_branch_name,
    validate_repo_name,
    validate_repo_owner,
)
from app.services.log_service import DatabaseOperationError, ProjectNotFoundError

logger = logging.getLogger(__name__)


class RepositoryAlreadyConnectedError(Exception):
    """Raised when attempting to connect a second repository to the same project."""


class RepositoryNotConnectedError(Exception):
    """Raised when a project has no connected GitHub repository."""


def _ensure_project_exists(db: Session, project_id: uuid.UUID) -> None:
    if db.execute(select(Project.id).where(Project.id == project_id)).scalar_one_or_none() is None:
        raise ProjectNotFoundError(f"Project '{project_id}' was not found.")


def _get_repo_or_raise(db: Session, project_id: uuid.UUID) -> GitHubRepository:
    _ensure_project_exists(db, project_id)
    repo = db.execute(
        select(GitHubRepository).where(GitHubRepository.project_id == project_id)
    ).scalar_one_or_none()
    if repo is None:
        raise RepositoryNotConnectedError(
            f"No GitHub repository is connected to project '{project_id}'."
        )
    return repo


def _normalize_optional_root_path(root_path: str | None) -> str | None:
    if root_path is None:
        return None
    normalized = normalize_and_validate_repo_path(root_path, allow_empty=True)
    return normalized or None


def connect_repository(
    db: Session,
    project_id: uuid.UUID,
    payload: GitHubRepositoryConnectRequest,
    *,
    github_client: GitHubClient | None = None,
) -> GitHubRepository:
    """Validate and connect a GitHub repository to a project (stores metadata only)."""
    try:
        _ensure_project_exists(db, project_id)
        existing = db.execute(
            select(GitHubRepository.id).where(GitHubRepository.project_id == project_id)
        ).scalar_one_or_none()
        if existing is not None:
            raise RepositoryAlreadyConnectedError(
                f"Project '{project_id}' already has a connected GitHub repository."
            )
    except (ProjectNotFoundError, RepositoryAlreadyConnectedError):
        raise
    except SQLAlchemyError as exc:
        logger.warning("Failed checking repository connection (%s).", type(exc).__name__)
        raise DatabaseOperationError("Failed to inspect repository connection.") from exc

    owner = validate_repo_owner(payload.owner)
    name = validate_repo_name(payload.name)
    root_path = _normalize_optional_root_path(payload.root_path)
    override_branch = (
        validate_branch_name(payload.default_branch)
        if payload.default_branch is not None and payload.default_branch.strip()
        else None
    )

    client = github_client if github_client is not None else get_github_client()
    metadata = client.get_repository(owner, name)
    branch = override_branch or metadata.default_branch
    commit = client.get_branch_commit(metadata.owner, metadata.name, branch)

    now = datetime.now(timezone.utc)
    record = GitHubRepository(
        id=uuid.uuid4(),
        project_id=project_id,
        owner=metadata.owner,
        name=metadata.name,
        full_name=metadata.full_name,
        default_branch=branch,
        is_private=metadata.is_private,
        root_path=root_path,
        repo_url=metadata.repo_url,
        last_commit_sha=commit.sha or None,
        last_synced_at=now,
        created_at=now,
        updated_at=now,
    )

    try:
        db.add(record)
        db.commit()
        db.refresh(record)
        return record
    except SQLAlchemyError as exc:
        db.rollback()
        logger.warning("Failed saving repository connection (%s).", type(exc).__name__)
        raise DatabaseOperationError("Failed to connect GitHub repository.") from exc


def get_connected_repository(db: Session, project_id: uuid.UUID) -> GitHubRepository:
    """Return connected GitHub repository metadata for a project."""
    try:
        return _get_repo_or_raise(db, project_id)
    except (ProjectNotFoundError, RepositoryNotConnectedError):
        raise
    except SQLAlchemyError as exc:
        logger.warning("Failed reading repository connection (%s).", type(exc).__name__)
        raise DatabaseOperationError("Failed to read GitHub repository.") from exc


def update_repository(
    db: Session,
    project_id: uuid.UUID,
    payload: GitHubRepositoryUpdateRequest,
    *,
    github_client: GitHubClient | None = None,
) -> GitHubRepository:
    """Update branch or root_path configuration for a connected repository."""
    try:
        repo = _get_repo_or_raise(db, project_id)
    except (ProjectNotFoundError, RepositoryNotConnectedError):
        raise
    except SQLAlchemyError as exc:
        logger.warning("Failed loading repository for update (%s).", type(exc).__name__)
        raise DatabaseOperationError("Failed to load GitHub repository.") from exc

    fields_set = payload.model_fields_set
    client = github_client if github_client is not None else get_github_client()

    if "default_branch" in fields_set and payload.default_branch is not None:
        new_branch = validate_branch_name(payload.default_branch)
        commit = client.get_branch_commit(repo.owner, repo.name, new_branch)
        repo.default_branch = new_branch
        repo.last_commit_sha = commit.sha or None
        repo.last_synced_at = datetime.now(timezone.utc)

    if "root_path" in fields_set:
        repo.root_path = _normalize_optional_root_path(payload.root_path)

    repo.updated_at = datetime.now(timezone.utc)

    try:
        db.commit()
        db.refresh(repo)
        return repo
    except SQLAlchemyError as exc:
        db.rollback()
        logger.warning("Failed updating repository connection (%s).", type(exc).__name__)
        raise DatabaseOperationError("Failed to update GitHub repository.") from exc


def disconnect_repository(db: Session, project_id: uuid.UUID) -> None:
    """Disconnect a GitHub repository from a project."""
    try:
        repo = _get_repo_or_raise(db, project_id)
        db.delete(repo)
        db.commit()
    except (ProjectNotFoundError, RepositoryNotConnectedError):
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        logger.warning("Failed disconnecting repository (%s).", type(exc).__name__)
        raise DatabaseOperationError("Failed to disconnect GitHub repository.") from exc


def explore_repository_tree(
    db: Session,
    project_id: uuid.UUID,
    *,
    ref: str | None = None,
    path: str | None = None,
    github_client: GitHubClient | None = None,
) -> GitHubTreeResponse:
    """Retrieve a filtered directory tree scoped to the connected repository."""
    repo = get_connected_repository(db, project_id)
    target_ref = validate_branch_name(ref) if ref else repo.default_branch

    if path is not None and path.strip():
        target_prefix = ensure_within_root_path(path, repo.root_path)
    else:
        target_prefix = repo.root_path

    client = github_client if github_client is not None else get_github_client()
    entries, truncated = client.get_tree(
        repo.owner,
        repo.name,
        target_ref,
        path_prefix=target_prefix,
    )

    return GitHubTreeResponse(
        repository=repo.full_name,
        ref=target_ref,
        root_path=repo.root_path,
        truncated=truncated,
        entries=[
            GitHubTreeEntryResponse(
                path=entry.path,
                type=entry.entry_type,
                size=entry.size,
                sha=entry.sha,
            )
            for entry in entries
        ],
    )


def retrieve_repository_file(
    db: Session,
    project_id: uuid.UUID,
    *,
    path: str,
    ref: str | None = None,
    github_client: GitHubClient | None = None,
) -> GitHubFileResponse:
    """Retrieve a single text file from the connected repository with safety checks."""
    repo = get_connected_repository(db, project_id)
    target_ref = validate_branch_name(ref) if ref else repo.default_branch
    safe_path = ensure_within_root_path(path, repo.root_path)

    settings = get_settings()
    client = github_client if github_client is not None else get_github_client()
    try:
        file_obj = client.get_file_content(
            repo.owner,
            repo.name,
            target_ref,
            safe_path,
            max_bytes=settings.github_max_file_bytes,
        )
    except GitHubValidationError:
        raise

    return GitHubFileResponse(
        repository=repo.full_name,
        ref=file_obj.ref,
        path=file_obj.path,
        sha=file_obj.sha,
        size=file_obj.size,
        content=file_obj.content,
    )
