"""Deterministic incident-to-source context retrieval from a connected GitHub repo."""

import logging
import re
from dataclasses import dataclass

from app.core.config import get_settings
from app.models.github_repository import GitHubRepository
from app.models.incident import Incident
from app.models.log_event import LogEvent
from app.services.github import GitHubClient, GitHubError, get_github_client
from app.services.github.path_utils import is_ignored_path, normalize_and_validate_repo_path

logger = logging.getLogger(__name__)

_PYTHON_TB_RE = re.compile(r'File "([^"]+)", line (\d+)(?:, in ([A-Za-z_][A-Za-z0-9_]*))?')
_JS_STACK_RE = re.compile(
    r"(?:at\s+(?:([A-Za-z0-9_.$<>]+)\s+\()?|\()([A-Za-z0-9_./\\-]+\.(?:[cm]?[jt]sx?|py|go|java|rb|php|rs|cs)):(\d+)(?::\d+)?\)?"
)
_GENERIC_PATH_LINE_RE = re.compile(
    r"\b([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)+\.(?:py|js|ts|tsx|jsx|go|java|rb|rs|cs|php))(?::(\d+))?\b"
)
_MODULE_RE = re.compile(r"\b([a-zA-Z_][a-zA-Z0-9_]*(?:\.[a-zA-Z_][a-zA-Z0-9_]*){1,5})\b")
_ERROR_TOKEN_RE = re.compile(r"\b([A-Z][A-Za-z0-9]*(?:Error|Exception|Timeout|Failure))\b")
_EXCERPT_RADIUS = 18


@dataclass(frozen=True)
class SourceSnippet:
    """Verified, line-numbered excerpt retrieved from a real repository file."""

    file_path: str
    start_line: int
    end_line: int
    excerpt: str
    retrieval_reason: str


@dataclass(frozen=True)
class SourceContextBundle:
    """Bounded collection of source excerpts attached to an investigation context."""

    repository_full_name: str
    ref: str
    commit_sha: str | None
    items: list[SourceSnippet]
    truncated: bool
    note: str | None = None


@dataclass(frozen=True)
class _SourceHints:
    path_hints: dict[str, int | None]  # normalized suffix -> preferred line number
    function_names: set[str]
    module_names: set[str]
    error_tokens: set[str]


def extract_source_hints(incident: Incident, log_events: list[LogEvent]) -> _SourceHints:
    """Extract stack trace paths, lines, functions, modules, and error types from logs."""
    texts: list[str] = [incident.title]
    if incident.description:
        texts.append(incident.description)
    for event in log_events:
        texts.append(event.message)
        if event.source:
            texts.append(event.source)
        if isinstance(event.event_metadata, dict):
            for key in ("traceback", "stack", "stack_trace", "file", "module", "function"):
                val = event.event_metadata.get(key)
                if isinstance(val, str):
                    texts.append(val)

    path_hints: dict[str, int | None] = {}
    function_names: set[str] = set()
    module_names: set[str] = set()
    error_tokens: set[str] = set()

    def _record_path(raw_path: str, line_no: int | None) -> None:
        cleaned = raw_path.strip().replace("\\", "/")
        # Strip leading absolute filesystem prefixes (e.g., /app/src/... or C:/proj/...)
        for marker in ("/app/", "/src/", "/server/", "/services/", "/pkg/", "/lib/"):
            idx = cleaned.find(marker)
            if idx != -1:
                cleaned = cleaned[idx + 1 :]
                break
        cleaned = re.sub(r"^[A-Za-z]:/", "", cleaned).lstrip("./")
        try:
            normalized = normalize_and_validate_repo_path(cleaned, allow_empty=False)
        except Exception:
            return
        if is_ignored_path(normalized):
            return
        if normalized not in path_hints or (path_hints[normalized] is None and line_no is not None):
            path_hints[normalized] = line_no

    for text in texts:
        for match in _PYTHON_TB_RE.finditer(text):
            _record_path(match.group(1), int(match.group(2)))
            if match.group(3) and match.group(3) != "<module>":
                function_names.add(match.group(3))

        for match in _JS_STACK_RE.finditer(text):
            if match.group(1):
                func = match.group(1).split(".")[-1]
                if func not in ("anonymous", "<anonymous>"):
                    function_names.add(func)
            _record_path(match.group(2), int(match.group(3)))

        for match in _GENERIC_PATH_LINE_RE.finditer(text):
            line_str = match.group(2)
            _record_path(match.group(1), int(line_str) if line_str else None)

        for match in _MODULE_RE.finditer(text):
            module_names.add(match.group(1))

        for match in _ERROR_TOKEN_RE.finditer(text):
            error_tokens.add(match.group(1))

    return _SourceHints(
        path_hints=path_hints,
        function_names=function_names,
        module_names=module_names,
        error_tokens=error_tokens,
    )


def _match_tree_files(
    tree_paths: list[str],
    hints: _SourceHints,
    max_files: int,
) -> tuple[list[tuple[str, int | None, str]], bool]:
    """Match extracted hints against verified repository tree paths."""
    scored: dict[str, tuple[int, int | None, str]] = {}

    def _register(repo_path: str, score: int, line_no: int | None, reason: str) -> None:
        existing = scored.get(repo_path)
        if existing is None or score > existing[0]:
            scored[repo_path] = (score, line_no, reason)

    for repo_path in tree_paths:
        lower_path = repo_path.lower()
        stem = lower_path.rsplit("/", 1)[-1].rsplit(".", 1)[0]

        # Priority 1: exact or suffix match from stack trace path.
        for hint_path, line_no in hints.path_hints.items():
            hint_lower = hint_path.lower()
            if lower_path == hint_lower:
                line_note = f" (line {line_no})" if line_no else ""
                _register(
                    repo_path,
                    100,
                    line_no,
                    f"Matched stack trace path '{hint_path}'{line_note}.",
                )
            elif lower_path.endswith(f"/{hint_lower}"):
                line_note = f" (line {line_no})" if line_no else ""
                _register(
                    repo_path,
                    90,
                    line_no,
                    f"Matched stack trace suffix '{hint_path}'{line_note}.",
                )

        # Priority 2: module name path match (e.g., services.billing -> services/billing.py).
        for module in hints.module_names:
            module_rel = module.replace(".", "/").lower()
            if (
                lower_path.endswith(f"/{module_rel}.py")
                or lower_path == f"{module_rel}.py"
                or lower_path.endswith(f"/{module_rel}.ts")
                or lower_path.endswith(f"/{module_rel}.js")
            ):
                _register(
                    repo_path,
                    60,
                    None,
                    f"Matched module reference '{module}'.",
                )

        # Priority 3: stem match against referenced function names.
        for func in hints.function_names:
            if len(func) >= 4 and func.lower() == stem:
                _register(
                    repo_path,
                    30,
                    None,
                    f"Filename matches referenced symbol '{func}'.",
                )

    ranked = sorted(scored.items(), key=lambda item: (-item[1][0], item[0]))
    truncated = len(ranked) > max_files
    selected = [(path, info[1], info[2]) for path, info in ranked[:max_files]]
    return selected, truncated


def _extract_excerpt(
    content: str,
    target_line: int | None,
    hints: _SourceHints,
    max_chars: int,
) -> tuple[int, int, str]:
    """Slice a focused, line-numbered excerpt bounded by max_chars."""
    lines = content.splitlines()
    if not lines:
        return 1, 1, ""

    anchor = target_line
    if anchor is None:
        search_terms = [*hints.function_names, *hints.error_tokens]
        for idx, line in enumerate(lines, start=1):
            if any(term in line for term in search_terms):
                anchor = idx
                break

    if anchor is not None and 1 <= anchor <= len(lines):
        start_line = max(1, anchor - _EXCERPT_RADIUS)
        end_line = min(len(lines), anchor + _EXCERPT_RADIUS)
    else:
        start_line = 1
        end_line = min(len(lines), 40)

    rendered_lines: list[str] = []
    current_chars = 0
    actual_end = start_line - 1
    for line_no in range(start_line, end_line + 1):
        formatted = f"{line_no:>4} | {lines[line_no - 1]}"
        extra = len(formatted) + (1 if rendered_lines else 0)
        if rendered_lines and current_chars + extra > max_chars:
            break
        if not rendered_lines and len(formatted) > max_chars:
            rendered_lines.append(formatted[:max_chars])
            actual_end = line_no
            break
        rendered_lines.append(formatted)
        current_chars += extra
        actual_end = line_no

    return start_line, max(start_line, actual_end), "\n".join(rendered_lines)


def retrieve_source_context(
    repository: GitHubRepository,
    incident: Incident,
    log_events: list[LogEvent],
    *,
    github_client: GitHubClient | None = None,
) -> SourceContextBundle:
    """Retrieve relevant source excerpts from the connected repository for an incident."""
    settings = get_settings()
    client = github_client if github_client is not None else get_github_client()
    ref = repository.default_branch
    hints = extract_source_hints(incident, log_events)

    if not hints.path_hints and not hints.module_names and not hints.function_names:
        return SourceContextBundle(
            repository_full_name=repository.full_name,
            ref=ref,
            commit_sha=repository.last_commit_sha,
            items=[],
            truncated=False,
            note="No file paths, module names, or symbol references were found in the incident logs.",
        )

    try:
        entries, tree_truncated = client.get_tree(
            repository.owner,
            repository.name,
            ref,
            path_prefix=repository.root_path,
        )
    except GitHubError as exc:
        logger.warning("Source context tree lookup failed (%s).", type(exc).__name__)
        return SourceContextBundle(
            repository_full_name=repository.full_name,
            ref=ref,
            commit_sha=repository.last_commit_sha,
            items=[],
            truncated=False,
            note="Source-code context could not be retrieved from GitHub at investigation time.",
        )

    blob_paths = [entry.path for entry in entries if entry.entry_type == "blob"]
    matched, match_truncated = _match_tree_files(
        blob_paths,
        hints,
        max_files=settings.source_context_max_files,
    )

    items: list[SourceSnippet] = []
    remaining_chars = settings.source_context_max_chars
    truncated = tree_truncated or match_truncated

    for file_path, line_no, reason in matched:
        if remaining_chars < 100:
            truncated = True
            break
        try:
            file_obj = client.get_file_content(
                repository.owner,
                repository.name,
                ref,
                file_path,
                max_bytes=settings.github_max_file_bytes,
            )
        except GitHubError as exc:
            logger.info("Skipping source file during context retrieval (%s).", type(exc).__name__)
            continue

        start_line, end_line, excerpt = _extract_excerpt(
            file_obj.content,
            line_no,
            hints,
            max_chars=min(remaining_chars, 3500),
        )
        if not excerpt:
            continue

        items.append(
            SourceSnippet(
                file_path=file_obj.path,
                start_line=start_line,
                end_line=end_line,
                excerpt=excerpt,
                retrieval_reason=reason,
            )
        )
        remaining_chars -= len(excerpt)

    return SourceContextBundle(
        repository_full_name=repository.full_name,
        ref=ref,
        commit_sha=repository.last_commit_sha,
        items=items,
        truncated=truncated,
        note=(
            "No matching repository files were found for the references in incident logs."
            if not items
            else None
        ),
    )
