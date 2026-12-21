"""Exceptions raised by LLM provider integrations."""


class LLMProviderError(Exception):
    """Base error for LLM provider failures (messages must never include secrets)."""


class LLMNotConfiguredError(LLMProviderError):
    """Raised when the configured LLM provider or API key is missing."""


class LLMAuthenticationError(LLMProviderError):
    """Raised when the provider rejects credentials (HTTP 401/403)."""


class LLMRateLimitError(LLMProviderError):
    """Raised when the provider rate-limits requests (HTTP 429)."""


class LLMTimeoutError(LLMProviderError):
    """Raised when a provider request exceeds the configured timeout."""


class LLMUnavailableError(LLMProviderError):
    """Raised when the provider is unreachable or returns a 5xx error."""


class LLMResponseFormatError(LLMProviderError):
    """Raised when the provider returns an invalid or unparseable response."""
