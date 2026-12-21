"""Groq Chat Completions API provider implementation using httpx."""

import logging
from typing import Any

import httpx

from app.services.llm.base import LLMProvider, LLMProviderResult
from app.services.llm.exceptions import (
    LLMAuthenticationError,
    LLMNotConfiguredError,
    LLMRateLimitError,
    LLMResponseFormatError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from app.services.llm.json_utils import extract_json_object

logger = logging.getLogger(__name__)


class GroqProvider(LLMProvider):
    """Direct REST integration with Groq's OpenAI-compatible Chat Completions API."""

    provider_name = "groq"

    def __init__(
        self,
        *,
        api_key: str | None,
        model_name: str,
        base_url: str = "https://api.groq.com/openai/v1",
        timeout_seconds: float = 30.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        if not api_key:
            raise LLMNotConfiguredError(
                "GROQ_API_KEY is not configured. Set it in server/.env to enable investigations."
            )
        self._api_key = api_key
        self.model_name = model_name
        self._endpoint = f"{base_url.rstrip('/')}/chat/completions"
        self._timeout_seconds = timeout_seconds
        self._http_client = http_client

    def _build_payload(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_format: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "model": self.model_name,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": response_format,
        }

    def _send_request(self, payload: dict[str, Any]) -> httpx.Response:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        try:
            if self._http_client is not None:
                return self._http_client.post(
                    self._endpoint,
                    headers=headers,
                    json=payload,
                    timeout=self._timeout_seconds,
                )
            with httpx.Client(timeout=self._timeout_seconds) as client:
                return client.post(
                    self._endpoint,
                    headers=headers,
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            logger.warning("Groq provider request timed out (%s).", type(exc).__name__)
            raise LLMTimeoutError("LLM provider request timed out.") from exc
        except httpx.RequestError as exc:
            logger.warning("Groq provider network error (%s).", type(exc).__name__)
            raise LLMUnavailableError("LLM provider is currently unreachable.") from exc

    def _handle_error_status(self, response: httpx.Response) -> None:
        status_code = response.status_code
        logger.warning("Groq provider returned HTTP %d.", status_code)

        if status_code in (401, 403):
            raise LLMAuthenticationError("LLM provider authentication failed.")
        if status_code == 429:
            raise LLMRateLimitError("LLM provider rate limit exceeded.")
        if status_code >= 500:
            raise LLMUnavailableError("LLM provider is temporarily unavailable.")
        raise LLMResponseFormatError("LLM provider rejected the investigation request.")

    def _supports_json_schema_fallback(self, response: httpx.Response) -> bool:
        if response.status_code != 400:
            return False
        body_lower = response.text.lower()
        return "response_format" in body_lower or "json_schema" in body_lower

    def _parse_completion_content(self, response: httpx.Response) -> dict[str, Any]:
        try:
            envelope = response.json()
        except ValueError as exc:
            raise LLMResponseFormatError("LLM provider returned non-JSON HTTP payload.") from exc

        try:
            content = envelope["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMResponseFormatError(
                "LLM provider response is missing message content."
            ) from exc

        if not isinstance(content, str):
            raise LLMResponseFormatError("LLM provider message content is not text.")

        return extract_json_object(content)

    def generate_structured_investigation(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: dict[str, Any],
    ) -> LLMProviderResult:
        """Call Groq with strict schema format, falling back to json_object if unsupported."""
        primary_format: dict[str, Any] = {
            "type": "json_schema",
            "json_schema": {
                "name": "investigation_report",
                "strict": False,
                "schema": response_schema,
            },
        }
        response = self._send_request(
            self._build_payload(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                response_format=primary_format,
            )
        )

        if self._supports_json_schema_fallback(response):
            logger.info("Groq model rejected json_schema format; falling back to json_object.")
            response = self._send_request(
                self._build_payload(
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    response_format={"type": "json_object"},
                )
            )

        if response.status_code >= 400:
            self._handle_error_status(response)

        parsed = self._parse_completion_content(response)
        return LLMProviderResult(
            parsed_content=parsed,
            provider=self.provider_name,
            model_name=self.model_name,
        )
