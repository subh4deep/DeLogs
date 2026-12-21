"""Path validation, traversal prevention, and file filtering for GitHub repositories."""

import posixpath
import re
from urllib.parse import unquote

from app.services.github.exceptions import GitHubValidationError

_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
_REPO_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")

IGNORED_DIRECTORY_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        ".github",
        ".venv",
        "venv",
        "env",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".next",
        ".nuxt",
        "dist",
        "build",
        "coverage",
        "vendor",
        "target",
        ".idea",
        ".vscode",
    }
)

BINARY_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".bmp",
        ".ico",
        ".webp",
        ".svg",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".bz2",
        ".xz",
        ".7z",
        ".exe",
        ".dll",
        ".pyd",
        ".so",
        ".dylib",
        ".bin",
        ".woff",
        ".woff2",
        ".ttf",
        ".otf",
        ".eot",
        ".mp3",
        ".mp4",
        ".wav",
        ".mov",
        ".avi",
        ".wasm",
        ".sqlite",
        ".sqlite3",
        ".db",
        ".pyc",
        ".pyo",
        ".class",
        ".jar",
        ".lock",
    }
)


def validate_repo_owner(owner: str) -> str:
    """Validate a GitHub repository owner/organization name."""
    cleaned = owner.strip()
    if not _OWNER_RE.match(cleaned):
        raise GitHubValidationError("Invalid GitHub repository owner.")
    return cleaned


def validate_repo_name(name: str) -> str:
    """Validate a GitHub repository name."""
    cleaned = name.strip()
    if not _REPO_NAME_RE.match(cleaned) or cleaned in (".", ".."):
        raise GitHubValidationError("Invalid GitHub repository name.")
    return cleaned


def validate_branch_name(branch: str) -> str:
    """Validate a GitHub branch or ref name against injection and traversal."""
    cleaned = branch.strip()
    if (
        not cleaned
        or len(cleaned) > 255
        or ".." in cleaned
        or "\\" in cleaned
        or _CONTROL_CHAR_RE.search(cleaned)
        or cleaned.startswith("/")
        or cleaned.endswith("/")
        or " " in cleaned
    ):
        raise GitHubValidationError("Invalid GitHub branch or ref name.")
    return cleaned


def normalize_and_validate_repo_path(path: str, *, allow_empty: bool = False) -> str:
    """Validate a repository-relative POSIX path and block all traversal attempts."""
    if _CONTROL_CHAR_RE.search(path):
        raise GitHubValidationError("Repository path contains invalid control characters.")

    # Decode percent-encoding repeatedly to block encoded traversal like %2e%2e%2f.
    decoded = path
    for _ in range(3):
        next_decoded = unquote(decoded)
        if next_decoded == decoded:
            break
        decoded = next_decoded

    if _CONTROL_CHAR_RE.search(decoded):
        raise GitHubValidationError("Repository path contains invalid encoded characters.")

    replaced = decoded.strip().replace("\\", "/")
    if not replaced or replaced == ".":
        if allow_empty:
            return ""
        raise GitHubValidationError("Repository file path must not be empty.")

    if replaced.startswith("/") or re.match(r"^[A-Za-z]:", replaced):
        raise GitHubValidationError("Absolute paths are not allowed.")

    parts = replaced.split("/")
    if any(part == ".." for part in parts):
        raise GitHubValidationError("Path traversal segments ('..') are not allowed.")

    normalized = posixpath.normpath(replaced).lstrip("./")
    if normalized in ("", "."):
        if allow_empty:
            return ""
        raise GitHubValidationError("Repository file path must not be empty.")
    if normalized.startswith("..") or "/.." in normalized:
        raise GitHubValidationError("Path traversal is not allowed.")

    return normalized


def ensure_within_root_path(path: str, root_path: str | None) -> str:
    """Validate a path and ensure it resides within the repository's configured root_path."""
    normalized = normalize_and_validate_repo_path(path, allow_empty=False)
    if not root_path:
        return normalized
    normalized_root = normalize_and_validate_repo_path(root_path, allow_empty=True)
    if not normalized_root:
        return normalized
    if normalized == normalized_root or normalized.startswith(f"{normalized_root}/"):
        return normalized
    raise GitHubValidationError("Requested path is outside the connected repository root_path.")


def is_ignored_path(path: str) -> bool:
    """Return True for binary files and generated/irrelevant directories."""
    parts = [part.lower() for part in path.split("/") if part]
    if any(part in IGNORED_DIRECTORY_NAMES for part in parts[:-1]):
        return True
    if parts and parts[-1] in IGNORED_DIRECTORY_NAMES:
        return True

    filename = parts[-1] if parts else ""
    if filename.endswith(".min.js") or filename.endswith(".min.css"):
        return True
    dot_idx = filename.rfind(".")
    if dot_idx != -1 and filename[dot_idx:] in BINARY_EXTENSIONS:
        return True
    return False


def is_binary_bytes(data: bytes) -> bool:
    """Heuristic check rejecting binary payloads (null bytes or invalid UTF-8)."""
    if b"\x00" in data:
        return True
    try:
        data.decode("utf-8")
        return False
    except UnicodeDecodeError:
        return True
