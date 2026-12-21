"""Pydantic schemas for GitHub repository management and exploration."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class GitHubRepositoryConnectRequest(BaseModel):
    """Request payload for connecting a GitHub repository to a project."""

    owner: str = Field(..., min_length=1, max_length=100)
    name: str = Field(..., min_length=1, max_length=100)
    default_branch: str | None = Field(default=None, max_length=255)
    root_path: str | None = Field(default=None, max_length=255)


class GitHubRepositoryUpdateRequest(BaseModel):
    """Request payload for updating connected repository settings."""

    default_branch: str | None = Field(default=None, max_length=255)
    root_path: str | None = Field(default=None, max_length=255)


class GitHubRepositoryResponse(BaseModel):
    """Connected GitHub repository metadata (never contains credentials)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    owner: str
    name: str
    full_name: str
    default_branch: str
    is_private: bool
    root_path: str | None
    repo_url: str
    last_commit_sha: str | None
    last_synced_at: datetime | None
    created_at: datetime
    updated_at: datetime


class GitHubTreeEntryResponse(BaseModel):
    """Single item in a filtered GitHub repository tree."""

    path: str
    type: str
    size: int | None
    sha: str


class GitHubTreeResponse(BaseModel):
    """Filtered directory/file listing for a connected GitHub repository."""

    repository: str
    ref: str
    root_path: str | None
    truncated: bool
    entries: list[GitHubTreeEntryResponse]


class GitHubFileResponse(BaseModel):
    """Retrieved UTF-8 text file content from a connected GitHub repository."""

    repository: str
    ref: str
    path: str
    sha: str
    size: int
    content: str
