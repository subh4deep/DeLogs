"""Factory resolving the configured LLM provider."""

from app.core.config import get_settings
from app.services.llm.base import LLMProvider
from app.services.llm.exceptions import LLMNotConfiguredError
from app.services.llm.groq_provider import GroqProvider


def get_llm_provider() -> LLMProvider:
    """Instantiate the configured LLM provider from environment settings."""
    settings = get_settings()
    provider_name = settings.llm_provider.strip().lower()

    if provider_name == "groq":
        return GroqProvider(
            api_key=settings.groq_api_key,
            model_name=settings.groq_model,
            base_url=settings.groq_base_url,
            timeout_seconds=settings.llm_timeout_seconds,
        )

    raise LLMNotConfiguredError(f"Unsupported LLM provider '{provider_name}'.")
