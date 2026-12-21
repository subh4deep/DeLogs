"""Abstract provider interface for structured AI incident investigations."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class LLMProviderResult:
    """Validated JSON object returned from an LLM provider alongside provenance."""

    parsed_content: dict[str, Any]
    provider: str
    model_name: str


class LLMProvider(ABC):
    """Provider abstraction allowing alternate LLMs without changing investigation logic."""

    provider_name: str
    model_name: str

    @abstractmethod
    def generate_structured_investigation(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: dict[str, Any],
    ) -> LLMProviderResult:
        """Send prompts to the LLM and return a parsed JSON object matching response_schema."""
