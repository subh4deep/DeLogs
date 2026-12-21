"""Read-only GitHub REST API client powered by httpx."""

import base64
import binascii
import logging
from dataclasses import dataclass
from urllib.parse import quote

import httpx

from app.services.github.exceptions import (
    GitHubAuthenticationError,
    GitHubNotFoundError,
    GitHubRateLimitError,
    GitHubTimeoutError,
    GitHubUnavailableError,
    GitHubValidationError,
)
from app.services.github.path_utils import (
    is_binary_bytes,
    is_ignored_path,
    normalize_and_validate_repo_path,
    validate_branch_name,
    validate_repo_name,
    validate_repo_owner,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class GitHubRepoMetadata:
    owner: str
    name: str
    full_name: str
    default_branch: str
    is_private: bool
    repo_url: str


@dataclass(frozen=True)
class GitHubCommitMetadata:
    sha: str
    message: str | None
    author_name: str | None
    committed_at: str | None


@dataclass(frozen=True)
class GitHubTreeEntry:
    path: str
    entry_type: str
    size: int | None
    sha: str


@dataclass(frozen=True)
class GitHubFileContent:
    path: str
    ref: str
    sha: str
    size: int
    content: str


class GitHubClient:
    """Read-only GitHub REST API client using an environment-supplied token."""

    def __init__(
        self,
        *,
        token: str | None = None,
        base_url: str = "https://api.github.com",
        timeout_seconds: float = 15.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self._token = token
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._http_client = http_client

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    def _request_json(self, path: str, *, params: dict[str, str] | None = None) -> dict:
        url = f"{self._base_url}{path}"
        try:
            if self._http_client is not None:
                response = self._http_client.get(
                    url,
                    headers=self._headers(),
                    params=params,
                    timeout=self._timeout_seconds,
                )
            else:
                with httpx.Client(timeout=self._timeout_seconds) as client:
                    response = client.get(url, headers=self._headers(), params=params)
        except httpx.TimeoutException as exc:
            logger.warning("GitHub API request timed out (%s).", type(exc).__name__)
            raise GitHubTimeoutError("GitHub API request timed out.") from exc
        except httpx.RequestError as exc:
            logger.warning("GitHub API network error (%s).", type(exc).__name__)
            raise GitHubUnavailableError("GitHub API is currently unreachable.") from exc

        if response.status_code >= 400:
            self._handle_error_status(response)

        try:
            data = response.json()
        except ValueError as exc:
            raise GitHubUnavailableError("GitHub API returned an invalid JSON payload.") from exc
        if not isinstance(data, dict):
            raise GitHubUnavailableError("GitHub API returned an unexpected payload shape.")
        return data

    def _handle_error_status(self, response: httpx.Response) -> None:
        code = response.status_code
        remaining = response.headers.get("x-ratelimit-remaining")
        logger.warning("GitHub API returned HTTP %d.", code)

        if code == 401:
            raise GitHubAuthenticationError("GitHub authentication failed.")
        if code == 429:
            raise GitHubRateLimitError("GitHub API rate limit exceeded.")
        if code == 403:
            body_lower = response.text.lower()
            if remaining == "0" or "rate limit" in body_lower:
                raise GitHubRateLimitError("GitHub API rate limit exceeded.")
            raise GitHubAuthenticationError("GitHub access denied for this repository.")
        if code == 404:
            raise GitHubNotFoundError("Requested GitHub resource was not found.")
        if code >= 500:
            raise GitHubUnavailableError("GitHub API is temporarily unavailable.")
        raise GitHubUnavailableError("GitHub API request could not be completed.")

    def get_repository(self, owner: str, repo: str) -> GitHubRepoMetadata:
        safe_owner = validate_repo_owner(owner)
        safe_repo = validate_repo_name(repo)
        data = self._request_json(f"/repos/{safe_owner}/{safe_repo}")

        return GitHubRepoMetadata(
            owner=str(data.get("owner", {}).get("login", safe_owner)),
            name=str(data.get("name", safe_repo)),
            full_name=str(data.get("full_name", f"{safe_owner}/{safe_repo}")),
            default_branch=str(data.get("default_branch", "main")),
            is_private=bool(data.get("private", False)),
            repo_url=str(data.get("html_url", f"https://github.com/{safe_owner}/{safe_repo}")),
        )

    def get_branch_commit(self, owner: str, repo: str, ref: str) -> GitHubCommitMetadata:
        safe_owner = validate_repo_owner(owner)
        safe_repo = validate_repo_name(repo)
        safe_ref = quote(validate_branch_name(ref), safe="")
        data = self._request_json(f"/repos/{safe_owner}/{safe_repo}/commits/{safe_ref}")

        commit_obj = data.get("commit") if isinstance(data.get("commit"), dict) else {}
        author_obj = commit_obj.get("author") if isinstance(commit_obj.get("author"), dict) else {}
        return GitHubCommitMetadata(
            sha=str(data.get("sha", ""))[:40],
            message=commit_obj.get("message") if isinstance(commit_obj.get("message"), str) else None,
            author_name=author_obj.get("name") if isinstance(author_obj.get("name"), str) else None,
            committed_at=author_obj.get("date") if isinstance(author_obj.get("date"), str) else None,
        )

    def get_tree(
        self,
        owner: str,
        repo: str,
        ref: str,
        *,
        path_prefix: str | None = None,
    ) -> tuple[list[GitHubTreeEntry], bool]:
        safe_owner = validate_repo_owner(owner)
        safe_repo = validate_repo_name(repo)
        safe_ref = quote(validate_branch_name(ref), safe="")
        prefix = (
            normalize_and_validate_repo_path(path_prefix, allow_empty=True)
            if path_prefix
            else ""
        )

        data = self._request_json(
            f"/repos/{safe_owner}/{safe_repo}/git/trees/{safe_ref}",
            params={"recursive": "1"},
        )
        truncated = bool(data.get("truncated", False))
        raw_tree = data.get("tree", [])
        if not isinstance(raw_tree, list):
            return [], truncated

        entries: list[GitHubTreeEntry] = []
        for item in raw_tree:
            if not isinstance(item, dict):
                continue
            item_path = item.get("path")
            item_type = item.get("type")
            if not isinstance(item_path, str) or not isinstance(item_type, str):
                continue
            if prefix and item_path != prefix and not item_path.startswith(f"{prefix}/"):
                continue
            if is_ignored_path(item_path):
                continue
            size_val = item.get("size")
            entries.append(
                GitHubTreeEntry(
                    path=item_path,
                    entry_type=item_type,
                    size=int(size_val) if isinstance(size_val, int) else None,
                    sha=str(item.get("sha", "")),
                )
            )
        return entries, truncated

    def get_file_content(
        self,
        owner: str,
        repo: str,
        ref: str,
        path: str,
        *,
        max_bytes: int,
    ) -> GitHubFileContent:
        safe_owner = validate_repo_owner(owner)
        safe_repo = validate_repo_name(repo)
        safe_ref = validate_branch_name(ref)
        safe_path = normalize_and_validate_repo_path(path, allow_empty=False)

        if is_ignored_path(safe_path):
            raise GitHubValidationError(
                f"File '{safe_path}' is ignored or has a binary/generated extension."
            )

        encoded_path = "/".join(quote(segment, safe="") for segment in safe_path.split("/"))
        data = self._request_json(
            f"/repos/{safe_owner}/{safe_repo}/contents/{encoded_path}",
            params={"ref": safe_ref},
        )

        if data.get("type") != "file":
            raise GitHubValidationError(f"Path '{safe_path}' is not a regular file.")

        reported_size = data.get("size")
        if isinstance(reported_size, int) and reported_size > max_bytes:
            raise GitHubValidationError(
                f"File '{safe_path}' exceeds the maximum allowed size of {max_bytes} bytes."
            )

        encoding = data.get("encoding")
        raw_content = data.get("content")
        if encoding != "base64" or not isinstance(raw_content, str):
            raise GitHubValidationError(
                f"File '{safe_path}' cannot be retrieved as a UTF-8 text file."
            )

        try:
            decoded_bytes = base64.b64decode(raw_content, validate=False)
        except (binascii.Error, ValueError) as exc:
            raise GitHubValidationError(f"File '{safe_path}' contains invalid encoding.") from exc

        if len(decoded_bytes) > max_bytes:
            raise GitHubValidationError(
                f"File '{safe_path}' exceeds the maximum allowed size of {max_bytes} bytes."
            )

        if is_binary_bytes(decoded_bytes):
            raise GitHubValidationError(f"Binary file '{safe_path}' is not supported.")

        return GitHubFileContent(
            path=safe_path,
            ref=safe_ref,
            sha=str(data.get("sha", "")),
            size=len(decoded_bytes),
            content=decoded_bytes.decode("utf-8"),
        )
