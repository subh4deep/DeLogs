"""Strict validator for AI-generated regression test payloads."""

import json
import uuid
from typing import Any

from pydantic import ValidationError

from app.schemas.regression_test import (
    GeneratedRegressionTestsPayload,
    GeneratedTestCase,
    SUPPORTED_LANGUAGE_FRAMEWORKS,
)
from app.services.investigation_context_service import redact_secrets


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
    ) -> list[GeneratedTestCase]:
        """Validate schema, limits, evidence references, source paths, and secret hygiene."""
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
