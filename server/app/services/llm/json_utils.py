"""Controlled JSON extraction helper for LLM responses."""

import json
import re
from typing import Any

from app.services.llm.exceptions import LLMResponseFormatError

_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Parse a JSON object from raw model output with controlled fallback extraction."""
    if not raw_text or not raw_text.strip():
        raise LLMResponseFormatError("LLM provider returned an empty response.")

    cleaned = raw_text.strip()

    # Attempt 1: direct JSON parse.
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # Attempt 2: extract content from a markdown code fence.
    fence_match = _CODE_FENCE_RE.search(cleaned)
    if fence_match:
        try:
            parsed = json.loads(fence_match.group(1).strip())
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    # Attempt 3: extract the outermost JSON object boundaries.
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(cleaned[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    raise LLMResponseFormatError("LLM provider did not return a valid JSON object.")
