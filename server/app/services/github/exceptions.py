"""Exceptions raised by GitHub integration services."""


class GitHubError(Exception):
    """Base error for GitHub operations (messages must never include tokens)."""


class GitHubAuthenticationError(GitHubError):
    """Raised when GitHub rejects credentials or denies repository access."""


class GitHubRateLimitError(GitHubError):
    """Raised when GitHub API rate limits are exceeded."""


class GitHubNotFoundError(GitHubError):
    """Raised when a GitHub repository, branch, or file does not exist."""


class GitHubTimeoutError(GitHubError):
    """Raised when a GitHub API request exceeds the configured timeout."""


class GitHubUnavailableError(GitHubError):
    """Raised when GitHub is unreachable or returns a 5xx error."""


class GitHubValidationError(GitHubError):
    """Raised for invalid repo names, traversal paths, binary files, or oversized files."""
