"""Project-scoped GitHub repository management and exploration API endpoints."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_db_session
from app.schemas.github import (
    GitHubFileResponse,
    GitHubRepositoryConnectRequest,
    GitHubRepositoryResponse,
    GitHubRepositoryUpdateRequest,
    GitHubTreeResponse,
)
from app.services.github import (
    GitHubAuthenticationError,
    GitHubNotFoundError,
    GitHubRateLimitError,
    GitHubTimeoutError,
    GitHubUnavailableError,
    GitHubValidationError,
)
from app.services.github_repository_service import (
    RepositoryAlreadyConnectedError,
    RepositoryNotConnectedError,
    connect_repository,
    disconnect_repository,
    explore_repository_tree,
    get_connected_repository,
    retrieve_repository_file,
    update_repository,
)
from app.services.log_service import DatabaseOperationError, ProjectNotFoundError

router = APIRouter(prefix="/projects/{project_id}/github/repository", tags=["github"])


def _handle_github_error(exc: Exception) -> HTTPException:
    if isinstance(exc, (ProjectNotFoundError, RepositoryNotConnectedError, GitHubNotFoundError)):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, RepositoryAlreadyConnectedError):
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    if isinstance(exc, GitHubValidationError):
        return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))
    if isinstance(
        exc,
        (
            GitHubAuthenticationError,
            GitHubRateLimitError,
            GitHubUnavailableError,
            DatabaseOperationError,
        ),
    ):
        return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))
    if isinstance(exc, GitHubTimeoutError):
        return HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail=str(exc))
    raise exc


@router.post(
    "",
    response_model=GitHubRepositoryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Connect a GitHub repository to a project",
)
def connect_project_repository(
    project_id: uuid.UUID,
    payload: GitHubRepositoryConnectRequest,
    db: Session = Depends(get_db_session),
) -> GitHubRepositoryResponse:
    """Validate read access and connect a GitHub repository (no token stored in DB)."""
    try:
        repo = connect_repository(db, project_id, payload)
    except Exception as exc:
        raise _handle_github_error(exc) from exc
    return GitHubRepositoryResponse.model_validate(repo)


@router.get(
    "",
    response_model=GitHubRepositoryResponse,
    summary="Get connected GitHub repository details",
)
def get_project_repository(
    project_id: uuid.UUID,
    db: Session = Depends(get_db_session),
) -> GitHubRepositoryResponse:
    """Return metadata for the project's connected GitHub repository."""
    try:
        repo = get_connected_repository(db, project_id)
    except Exception as exc:
        raise _handle_github_error(exc) from exc
    return GitHubRepositoryResponse.model_validate(repo)


@router.patch(
    "",
    response_model=GitHubRepositoryResponse,
    summary="Update connected GitHub repository configuration",
)
def patch_project_repository(
    project_id: uuid.UUID,
    payload: GitHubRepositoryUpdateRequest,
    db: Session = Depends(get_db_session),
) -> GitHubRepositoryResponse:
    """Update default_branch or root_path for the connected repository."""
    try:
        repo = update_repository(db, project_id, payload)
    except Exception as exc:
        raise _handle_github_error(exc) from exc
    return GitHubRepositoryResponse.model_validate(repo)


@router.delete(
    "",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Disconnect the GitHub repository from a project",
)
def delete_project_repository(
    project_id: uuid.UUID,
    db: Session = Depends(get_db_session),
) -> Response:
    """Remove the project's GitHub repository connection."""
    try:
        disconnect_repository(db, project_id)
    except Exception as exc:
        raise _handle_github_error(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/tree",
    response_model=GitHubTreeResponse,
    summary="Explore connected repository directory structure",
)
def get_project_repository_tree(
    project_id: uuid.UUID,
    ref: str | None = Query(default=None, description="Optional branch, tag, or commit SHA."),
    path: str | None = Query(default=None, description="Optional subdirectory prefix."),
    db: Session = Depends(get_db_session),
) -> GitHubTreeResponse:
    """Return a filtered repository tree excluding binary/generated files."""
    try:
        return explore_repository_tree(db, project_id, ref=ref, path=path)
    except Exception as exc:
        raise _handle_github_error(exc) from exc


@router.get(
    "/file",
    response_model=GitHubFileResponse,
    summary="Retrieve a file from the connected repository",
)
def get_project_repository_file(
    project_id: uuid.UUID,
    path: str = Query(..., min_length=1, description="Repository-relative file path."),
    ref: str | None = Query(default=None, description="Optional branch, tag, or commit SHA."),
    db: Session = Depends(get_db_session),
) -> GitHubFileResponse:
    """Retrieve a bounded UTF-8 text file from the connected GitHub repository."""
    try:
        return retrieve_repository_file(db, project_id, path=path, ref=ref)
    except Exception as exc:
        raise _handle_github_error(exc) from exc
