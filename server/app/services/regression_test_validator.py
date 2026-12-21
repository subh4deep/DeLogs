"""Strict validator for AI-generated regression test payloads.

Note on static validation limits:
Python validation uses `ast.parse()` plus AST inspection without executing code.
JavaScript/TypeScript validation uses comment-stripping, delimiter balancing, and
conservative structural/assertion checks without executing code or invoking a full
JS/TS compiler. Static checks prevent common meaningless, malformed, or unsafe
patterns, but they cannot prove full runtime semantics or test effectiveness.
"""

import ast
import json
import re
import uuid
from typing import Any

from pydantic import ValidationError

from app.schemas.regression_test import (
    GeneratedRegressionTestsPayload,
    GeneratedTestCase,
    SUPPORTED_LANGUAGE_FRAMEWORKS,
)
from app.services.investigation_context_service import redact_secrets

# Python safety rules (AST-based; never executes generated code).
_BLOCKED_PYTHON_MODULES: frozenset[str] = frozenset({"subprocess", "shutil", "pty"})
_BLOCKED_PYTHON_DIRECT_CALLS: frozenset[str] = frozenset(
    {"eval", "exec", "compile", "__import__"}
)
_BLOCKED_PYTHON_OS_ATTRS: frozenset[str] = frozenset(
    {
        "system",
        "popen",
        "remove",
        "unlink",
        "rmdir",
        "removedirs",
        "rename",
        "replace",
        "execl",
        "execle",
        "execlp",
        "execlpe",
        "execv",
        "execve",
        "execvp",
        "execvpe",
        "spawnl",
        "spawnle",
        "spawnlp",
        "spawnlpe",
        "spawnv",
        "spawnve",
        "spawnvp",
        "spawnvpe",
    }
)
_BLOCKED_PYTHON_SHUTIL_ATTRS: frozenset[str] = frozenset({"rmtree", "move"})
_BLOCKED_PYTHON_PATH_METHODS: frozenset[str] = frozenset({"unlink", "rmdir"})
_WRITE_OPEN_MODE_CHARS: frozenset[str] = frozenset({"w", "a", "x", "+"})

# JavaScript / TypeScript safety & structure rules (run on comment-stripped code).
_JS_DANGEROUS_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"""(?:require\s*\(\s*|from\s+)['"](?:node:)?child_process['"]"""), "child_process usage"),
    (re.compile(r"\b(?:execSync|execFileSync|spawn|spawnSync|fork)\s*\("), "shell process execution"),
    (re.compile(r"\b(?:fs\.)?(?:rmSync|rm|unlinkSync|unlink|rmdirSync|rmdir|writeFileSync|writeFile|appendFileSync)\s*\("), "filesystem mutation"),
    (re.compile(r"\beval\s*\("), "dynamic eval() execution"),
    (re.compile(r"\bnew\s+Function\s*\("), "dynamic Function constructor execution"),
)
_JS_TEST_CALL_RE = re.compile(r"\b(?:test|it)\s*\(")
_JS_TODO_TEST_RE = re.compile(r"\b(?:test|it)\.todo\s*\(")
_JS_EXPECT_START_RE = re.compile(r"\bexpect\s*\(")
_JS_MATCHER_CHAIN_RE = re.compile(
    r"^\s*(?:\.\s*(?:not|resolves|rejects))*"
    r"\s*\.\s*(?:toBe|toEqual|toStrictEqual|toThrow|toThrowError|toHaveBeenCalled|"
    r"toHaveBeenCalledWith|toHaveBeenCalledTimes|toContain|toContainEqual|toMatch|"
    r"toMatchObject|toBeDefined|toBeUndefined|toBeNull|toBeTruthy|toBeFalsy|"
    r"toBeGreaterThan|toBeGreaterThanOrEqual|toBeLessThan|toBeLessThanOrEqual|"
    r"toHaveLength|toHaveProperty|toBeInstanceOf|toBeCloseTo|toMatchSnapshot)\b"
)
_JS_TAUTOLOGICAL_EXPECT_RE = re.compile(
    r"\bexpect\s*\(\s*(true|false|null|undefined|-?\d+(?:\.\d+)?|(['\"])(?:\\.|(?!\2).)*\2)\s*\)"
    r"\s*\.\s*(?:toBe|toEqual|toStrictEqual)\s*\(\s*\1\s*\)",
    re.IGNORECASE,
)


def _count_meaningful_js_expects(body: str) -> int:
    """Count expect(...) calls with a matcher chain using balanced paren matching."""
    count = 0
    n = len(body)
    for match in _JS_EXPECT_START_RE.finditer(body):
        i = match.end()
        depth = 1
        in_quote: str | None = None
        while i < n:
            ch = body[i]
            if in_quote is not None:
                if ch == "\\" and i + 1 < n:
                    i += 2
                    continue
                if ch == in_quote:
                    in_quote = None
                i += 1
                continue
            if ch in ("'", '"', "`"):
                in_quote = ch
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    if _JS_MATCHER_CHAIN_RE.match(body[i + 1 :]):
                        count += 1
                    break
            i += 1
    return count


class RegressionTestValidationError(Exception):
    """Raised when generated regression tests fail schema, security, or provenance checks."""


def validate_language_framework(language: str, framework: str) -> tuple[str, str]:
    """Ensure the requested language and framework pair is explicitly supported."""
    norm_lang = language.strip().lower()
    norm_fw = framework.strip().lower()
    allowed_frameworks = SUPPORTED_LANGUAGE_FRAMEWORKS.get(norm_lang)
    if allowed_frameworks is None or norm_fw not in allowed_frameworks:
        raise RegressionTestValidationError(
            f"Unsupported language/framework combination: '{norm_lang}' / '{norm_fw}'. "
            "Supported pairs are python/pytest, javascript/jest, and typescript/jest."
        )
    return norm_lang, norm_fw


def _is_tautological_python_assert(node: ast.Assert) -> bool:
    test = node.test
    if isinstance(test, ast.Constant):
        return bool(test.value) is True
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        if isinstance(test.operand, ast.Constant):
            return bool(test.operand.value) is False
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and len(test.comparators) == 1:
        op = test.ops[0]
        if isinstance(op, (ast.Eq, ast.Is, ast.LtE, ast.GtE)):
            if ast.dump(test.left) == ast.dump(test.comparators[0]):
                return True
    return False


def _is_stub_statement(stmt: ast.stmt) -> bool:
    if isinstance(stmt, ast.Pass):
        return True
    if isinstance(stmt, ast.Expr):
        val = stmt.value
        if isinstance(val, ast.Constant) and (val.value is Ellipsis or isinstance(val.value, str)):
            return True
    return False


def _is_pytest_raises_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if isinstance(func, ast.Attribute) and func.attr == "raises":
        if isinstance(func.value, ast.Name) and func.value.id == "pytest":
            return True
    if isinstance(func, ast.Name) and func.id == "raises":
        return True
    return False


def _check_python_safety(tree: ast.Module, idx: int) -> None:
    """Inspect Python AST for shell execution, destructive FS ops, and dynamic execution."""
    module_aliases: dict[str, str] = {}
    imported_symbol_origins: dict[str, tuple[str, str]] = {}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in _BLOCKED_PYTHON_MODULES:
                    raise RegressionTestValidationError(
                        f"Test case {idx} imports disallowed module '{root}'."
                    )
                local_name = alias.asname or root
                module_aliases[local_name] = alias.name
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            root = mod.split(".")[0]
            if root in _BLOCKED_PYTHON_MODULES:
                raise RegressionTestValidationError(
                    f"Test case {idx} imports from disallowed module '{root}'."
                )
            for alias in node.names:
                local_name = alias.asname or alias.name
                imported_symbol_origins[local_name] = (root, alias.name)

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func

        if isinstance(func, ast.Name):
            name = func.id
            if name in _BLOCKED_PYTHON_DIRECT_CALLS:
                raise RegressionTestValidationError(
                    f"Test case {idx} contains disallowed dynamic execution call '{name}()'."
                )
            origin = imported_symbol_origins.get(name)
            if origin is not None:
                orig_mod, orig_sym = origin
                if orig_mod == "os" and orig_sym in _BLOCKED_PYTHON_OS_ATTRS:
                    raise RegressionTestValidationError(
                        f"Test case {idx} contains disallowed OS call '{orig_sym}()'."
                    )
                if orig_mod == "shutil" and orig_sym in _BLOCKED_PYTHON_SHUTIL_ATTRS:
                    raise RegressionTestValidationError(
                        f"Test case {idx} contains disallowed filesystem call '{orig_sym}()'."
                    )
            if name == "open":
                mode_node: ast.AST | None = None
                if len(node.args) >= 2:
                    mode_node = node.args[1]
                else:
                    for kw in node.keywords:
                        if kw.arg == "mode":
                            mode_node = kw.value
                            break
                if (
                    isinstance(mode_node, ast.Constant)
                    and isinstance(mode_node.value, str)
                    and any(ch in mode_node.value for ch in _WRITE_OPEN_MODE_CHARS)
                ):
                    raise RegressionTestValidationError(
                        f"Test case {idx} opens a file for writing/mutation."
                    )

        elif isinstance(func, ast.Attribute):
            attr = func.attr
            if isinstance(func.value, ast.Name):
                target_mod = module_aliases.get(func.value.id, func.value.id)
                root_mod = target_mod.split(".")[0]
                if root_mod == "os" and attr in _BLOCKED_PYTHON_OS_ATTRS:
                    raise RegressionTestValidationError(
                        f"Test case {idx} contains disallowed OS call 'os.{attr}()'."
                    )
                if root_mod == "shutil" and attr in _BLOCKED_PYTHON_SHUTIL_ATTRS:
                    raise RegressionTestValidationError(
                        f"Test case {idx} contains disallowed filesystem call 'shutil.{attr}()'."
                    )
                if root_mod == "subprocess":
                    raise RegressionTestValidationError(
                        f"Test case {idx} contains disallowed subprocess call."
                    )
            if attr in _BLOCKED_PYTHON_PATH_METHODS:
                raise RegressionTestValidationError(
                    f"Test case {idx} contains disallowed filesystem deletion call '.{attr}()'."
                )


def _validate_python_pytest(code: str, idx: int) -> None:
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise RegressionTestValidationError(
            f"Test case {idx} contains invalid Python syntax."
        ) from exc

    _check_python_safety(tree, idx)

    test_funcs: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
            test_funcs.append(node)
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            for member in node.body:
                if (
                    isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and member.name.startswith("test_")
                ):
                    test_funcs.append(member)

    if not test_funcs:
        raise RegressionTestValidationError(
            f"Test case {idx} must define at least one pytest 'test_*' function or Test* method."
        )

    for func in test_funcs:
        effective_body = [stmt for stmt in func.body if not _is_stub_statement(stmt)]
        if not effective_body:
            raise RegressionTestValidationError(
                f"Test case {idx} contains an empty or stub test function '{func.name}'."
            )

        meaningful_assertions = 0
        tautological_assertions = 0

        for node in ast.walk(func):
            if isinstance(node, ast.Assert):
                if _is_tautological_python_assert(node):
                    tautological_assertions += 1
                else:
                    meaningful_assertions += 1
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                if any(_is_pytest_raises_call(item.context_expr) for item in node.items):
                    with_body = [stmt for stmt in node.body if not _is_stub_statement(stmt)]
                    if with_body:
                        meaningful_assertions += 1
            elif _is_pytest_raises_call(node):
                # Standalone pytest.raises(Exc, fn, ...) form
                if isinstance(node, ast.Call) and len(node.args) >= 2:
                    meaningful_assertions += 1

        if tautological_assertions > 0 and meaningful_assertions == 0:
            raise RegressionTestValidationError(
                f"Test case {idx} function '{func.name}' contains only placeholder/tautological assertions."
            )
        if meaningful_assertions == 0:
            raise RegressionTestValidationError(
                f"Test case {idx} function '{func.name}' is missing a meaningful assertion or pytest.raises check."
            )


def _strip_js_comments(code: str) -> str:
    """Strip JS/TS comments while preserving quoted string literals."""
    out: list[str] = []
    i = 0
    n = len(code)
    in_quote: str | None = None

    while i < n:
        ch = code[i]
        nxt = code[i + 1] if i + 1 < n else ""

        if in_quote is not None:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(nxt)
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
            i += 1
            continue

        if ch in ("'", '"', "`"):
            in_quote = ch
            out.append(ch)
            i += 1
            continue

        if ch == "/" and nxt == "/":
            i += 2
            while i < n and code[i] != "\n":
                i += 1
            continue

        if ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (code[i] == "*" and code[i + 1] == "/"):
                if code[i] == "\n":
                    out.append("\n")
                i += 1
            i += 2
            continue

        out.append(ch)
        i += 1

    return "".join(out)


def _check_js_delimiters_balanced(code: str, idx: int) -> None:
    """Verify balanced (), {}, and [] outside strings in comment-stripped JS/TS code."""
    stack: list[str] = []
    matching = {")": "(", "}": "{", "]": "["}
    in_quote: str | None = None
    i = 0
    n = len(code)

    while i < n:
        ch = code[i]
        if in_quote is not None:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
            i += 1
            continue
        if ch in ("'", '"', "`"):
            in_quote = ch
            i += 1
            continue
        if ch in ("(", "{", "["):
            stack.append(ch)
        elif ch in matching:
            if not stack or stack[-1] != matching[ch]:
                raise RegressionTestValidationError(
                    f"Test case {idx} contains malformed JavaScript/TypeScript delimiters."
                )
            stack.pop()
        i += 1

    if in_quote is not None or stack:
        raise RegressionTestValidationError(
            f"Test case {idx} contains unclosed quotes or delimiters."
        )


def _extract_js_test_bodies(code: str) -> list[str]:
    """Extract callback bodies of `test(...)` and `it(...)` calls via balanced matching."""
    bodies: list[str] = []
    for match in _JS_TEST_CALL_RE.finditer(code):
        start = match.end()
        paren_depth = 1
        i = start
        n = len(code)
        in_quote: str | None = None
        call_end = -1
        while i < n:
            ch = code[i]
            if in_quote is not None:
                if ch == "\\" and i + 1 < n:
                    i += 2
                    continue
                if ch == in_quote:
                    in_quote = None
                i += 1
                continue
            if ch in ("'", '"', "`"):
                in_quote = ch
            elif ch == "(":
                paren_depth += 1
            elif ch == ")":
                paren_depth -= 1
                if paren_depth == 0:
                    call_end = i
                    break
            i += 1

        if call_end == -1:
            continue
        call_args = code[start:call_end]
        arrow_idx = call_args.find("=>")
        fn_idx = call_args.find("function")
        callback_pos = -1
        if arrow_idx != -1:
            callback_pos = arrow_idx + 2
        elif fn_idx != -1:
            callback_pos = fn_idx
        if callback_pos == -1:
            continue

        brace_open = call_args.find("{", callback_pos)
        if brace_open == -1:
            # Concise expression arrow callback (e.g., `() => expect(x).toBe(1)`)
            bodies.append(call_args[callback_pos:].strip())
            continue

        brace_depth = 1
        j = brace_open + 1
        in_q: str | None = None
        body_end = -1
        while j < len(call_args):
            c = call_args[j]
            if in_q is not None:
                if c == "\\" and j + 1 < len(call_args):
                    j += 2
                    continue
                if c == in_q:
                    in_q = None
                j += 1
                continue
            if c in ("'", '"', "`"):
                in_q = c
            elif c == "{":
                brace_depth += 1
            elif c == "}":
                brace_depth -= 1
                if brace_depth == 0:
                    body_end = j
                    break
            j += 1
        if body_end != -1:
            bodies.append(call_args[brace_open + 1 : body_end].strip())
    return bodies


def _validate_js_jest(code: str, idx: int) -> None:
    stripped = _strip_js_comments(code)
    _check_js_delimiters_balanced(stripped, idx)

    for pattern, label in _JS_DANGEROUS_PATTERNS:
        if pattern.search(stripped):
            raise RegressionTestValidationError(
                f"Test case {idx} contains disallowed {label}."
            )

    if _JS_TODO_TEST_RE.search(stripped):
        raise RegressionTestValidationError(
            f"Test case {idx} contains a placeholder test.todo()/it.todo() block."
        )

    bodies = _extract_js_test_bodies(stripped)
    if not bodies:
        raise RegressionTestValidationError(
            f"Test case {idx} must include at least one Jest test() or it() block."
        )

    for body in bodies:
        if not body or body in (";", "{}"):
            raise RegressionTestValidationError(
                f"Test case {idx} contains an empty or comment-only Jest test callback."
            )
        tautologies = len(_JS_TAUTOLOGICAL_EXPECT_RE.findall(body))
        cleaned_body = _JS_TAUTOLOGICAL_EXPECT_RE.sub("", body)
        meaningful_expects = _count_meaningful_js_expects(cleaned_body)
        if tautologies > 0 and meaningful_expects == 0:
            raise RegressionTestValidationError(
                f"Test case {idx} contains only placeholder/tautological expect() assertions."
            )
        if meaningful_expects == 0:
            raise RegressionTestValidationError(
                f"Test case {idx} is missing a meaningful Jest expect() assertion."
            )


def _validate_target_function_grounding(
    case: GeneratedTestCase,
    idx: int,
    source_excerpts_by_path: dict[str, str] | None,
    source_excerpts_truncated: bool,
) -> None:
    if not case.target_function or not source_excerpts_by_path:
        return
    excerpt = source_excerpts_by_path.get(case.target_file)
    if not excerpt or not excerpt.strip():
        return
    if source_excerpts_truncated or "[truncated]" in excerpt.lower():
        return

    symbol = case.target_function.split(".")[-1].strip()
    if not symbol:
        return
    if not re.search(rf"\b{re.escape(symbol)}\b", excerpt):
        raise RegressionTestValidationError(
            f"Test case {idx} references target_function '{case.target_function}' "
            f"which was not found in retrieved source excerpt for '{case.target_file}'."
        )


class RegressionTestValidator:
    """Validates LLM-generated regression test cases with zero silent acceptance."""

    def __init__(
        self,
        *,
        max_code_chars: int,
        max_total_chars: int,
    ) -> None:
        self._max_code_chars = max_code_chars
        self._max_total_chars = max_total_chars

    def validate(
        self,
        raw_content: dict[str, Any],
        *,
        expected_language: str,
        expected_framework: str,
        max_test_cases: int,
        allowed_log_evidence_ids: set[uuid.UUID],
        allowed_source_paths: set[str],
        source_excerpts_by_path: dict[str, str] | None = None,
        source_excerpts_truncated: bool = False,
    ) -> list[GeneratedTestCase]:
        """Validate schema, quality, safety, grounding, evidence, and limits."""
        if not isinstance(raw_content, dict):
            raise RegressionTestValidationError("LLM output must be a JSON object.")

        serialized = json.dumps(raw_content, ensure_ascii=False)
        if len(serialized) > self._max_total_chars:
            raise RegressionTestValidationError(
                f"Generated response exceeds maximum allowed size of {self._max_total_chars} characters."
            )

        try:
            parsed = GeneratedRegressionTestsPayload.model_validate(raw_content)
        except ValidationError as exc:
            raise RegressionTestValidationError(
                "Generated regression tests failed schema validation."
            ) from exc

        if len(parsed.test_cases) > max_test_cases:
            raise RegressionTestValidationError(
                f"LLM returned {len(parsed.test_cases)} test cases, exceeding limit of {max_test_cases}."
            )

        seen_titles: set[str] = set()
        for idx, case in enumerate(parsed.test_cases):
            # Strict language/framework verification.
            if case.language != expected_language or case.framework != expected_framework:
                raise RegressionTestValidationError(
                    f"Test case {idx} returned unsupported or mismatched language/framework "
                    f"('{case.language}'/'{case.framework}')."
                )
            validate_language_framework(case.language, case.framework)

            # Code size limit.
            if len(case.test_code) > self._max_code_chars:
                raise RegressionTestValidationError(
                    f"Test case {idx} exceeds maximum code length of {self._max_code_chars} characters."
                )

            # Secret hygiene check: refuse to persist any obvious secret inside generated code.
            if redact_secrets(case.test_code) != case.test_code:
                raise RegressionTestValidationError(
                    f"Test case {idx} contains potential embedded credentials or secrets."
                )

            # Language-specific structure, assertion quality, and dangerous code checks.
            if case.language == "python" and case.framework == "pytest":
                _validate_python_pytest(case.test_code, idx)
            elif case.language in ("javascript", "typescript") and case.framework == "jest":
                _validate_js_jest(case.test_code, idx)

            # Duplicate title prevention inside a single generation batch.
            title_key = case.title.lower()
            if title_key in seen_titles:
                raise RegressionTestValidationError(
                    f"Duplicate generated test title detected: '{case.title}'."
                )
            seen_titles.add(title_key)

            # Target file and related source paths must match validated investigation source_evidence.
            if case.target_file not in allowed_source_paths:
                raise RegressionTestValidationError(
                    f"Test case {idx} references target_file '{case.target_file}' "
                    "which is not in validated source context."
                )
            invalid_paths = [
                path for path in case.related_source_file_paths if path not in allowed_source_paths
            ]
            if invalid_paths:
                raise RegressionTestValidationError(
                    f"Test case {idx} references unvalidated source file path(s)."
                )

            # Ground target_function against retrieved source excerpt when not truncated.
            _validate_target_function_grounding(
                case,
                idx,
                source_excerpts_by_path,
                source_excerpts_truncated,
            )

            # Log evidence IDs must match validated investigation evidence.
            invalid_log_ids = [
                str(ev_id)
                for ev_id in case.related_log_evidence_ids
                if ev_id not in allowed_log_evidence_ids
            ]
            if invalid_log_ids:
                raise RegressionTestValidationError(
                    f"Test case {idx} references unvalidated log evidence ID(s)."
                )

        return parsed.test_cases
