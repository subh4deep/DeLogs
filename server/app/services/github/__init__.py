"""GitHub integration service package."""

from app.core.config import get_settings
from app.services.github.client import (
    GitHubClient,
    GitHubCommitMetadata,
    GitHubFileContent,
    GitHubRepoMetadata,
    GitHubTreeEntry,
)
from app.services.github.exceptions import (
    GitHubAuthenticationError,
    GitHubError,
    GitHubNotFoundError,
    GitHubRateLimitError,
    GitHubTimeoutError,
    GitHubUnavailableError,
    GitHubValidationError,
)


def get_github_client() -> GitHubClient:
    """Instantiate a read-only GitHubClient from environment settings."""
    settings = get_settings()
    return GitHubClient(
        token=settings.github_token,
        base_url=settings.github_api_base_url,
        timeout_seconds=settings.github_timeout_seconds,
    )


__all__ = [
    "GitHubAuthenticationError",
    "GitHubClient",
    "GitHubCommitMetadata",
    "GitHubError",
    "GitHubFileContent",
    "GitHubNotFoundError",
    "GitHubRateLimitError",
    "GitHubRepoMetadata",
    "GitHubTimeoutError",
    "GitHubTreeEntry",
    "GitHubUnavailableError",
    "GitHubValidationError",
    "get_github_client",
]
