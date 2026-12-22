"""Environment-based application configuration."""

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVER_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = SERVER_DIR / ".env"


class Settings(BaseSettings):
    """Application settings loaded from environment variables and server/.env."""

    app_name: str = "DeLogs API"
    app_version: str = "0.1.0"
    environment: str = "development"
    app_debug: bool = False
    cors_origins: str = "http://localhost:5173"
    database_url: str | None = None
    incident_grouping_window_minutes: int = 10

    # LLM provider configuration (secrets loaded exclusively from environment / server/.env)
    llm_provider: str = "groq"
    groq_api_key: str | None = None
    groq_model: str = "llama-3.3-70b-versatile"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    llm_timeout_seconds: float = 30.0
    investigation_max_logs: int = 50
    investigation_max_context_chars: int = 24000

    # GitHub read-only integration (token loaded exclusively from environment / server/.env)
    github_token: str | None = None
    github_api_base_url: str = "https://api.github.com"
    github_timeout_seconds: float = 15.0
    github_max_file_bytes: int = 100_000
    source_context_max_files: int = 5
    source_context_max_chars: int = 12_000

    # Regression test generation limits
    regression_test_max_cases: int = 5
    regression_test_max_code_chars: int = 8_000
    regression_test_max_total_chars: int = 32_000
    regression_test_max_context_chars: int = 24_000

    # Isolated Docker sandbox execution settings
    sandbox_docker_binary: str = "docker"
    sandbox_python_image: str = "delogs-runner-python:0.1.0"
    sandbox_node_image: str = "delogs-runner-node:0.1.0"
    sandbox_timeout_seconds: float = 30.0
    sandbox_cpus: float = 1.0
    sandbox_memory_mb: int = 256
    sandbox_pids_limit: int = 64
    sandbox_max_output_bytes: int = 65_536

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("database_url", "groq_api_key", "github_token", mode="before")
    @classmethod
    def normalize_optional_secret(cls, value: object) -> object:
        """Treat blank secret/URL strings as unconfigured."""
        if isinstance(value, str):
            stripped = value.strip()
            return stripped or None
        return value

    @field_validator("incident_grouping_window_minutes")
    @classmethod
    def validate_grouping_window(cls, value: int) -> int:
        """Ensure the incident grouping window is at least 1 minute."""
        if value < 1:
            raise ValueError("INCIDENT_GROUPING_WINDOW_MINUTES must be >= 1.")
        return value

    @field_validator(
        "llm_timeout_seconds",
        "github_timeout_seconds",
        "sandbox_timeout_seconds",
        "sandbox_cpus",
    )
    @classmethod
    def validate_positive_float(cls, value: float) -> float:
        """Ensure timeouts and CPU limits are positive."""
        if value <= 0:
            raise ValueError("Configured float limit must be > 0.")
        return value

    @field_validator(
        "investigation_max_logs",
        "source_context_max_files",
        "regression_test_max_cases",
        "sandbox_pids_limit",
    )
    @classmethod
    def validate_positive_count(cls, value: int) -> int:
        """Ensure count limits are at least 1."""
        if value < 1:
            raise ValueError("Configured count limit must be >= 1.")
        return value

    @field_validator("sandbox_memory_mb")
    @classmethod
    def validate_sandbox_memory(cls, value: int) -> int:
        """Ensure sandbox memory limit is at least 64 MB."""
        if value < 64:
            raise ValueError("SANDBOX_MEMORY_MB must be >= 64.")
        return value

    @field_validator("sandbox_max_output_bytes")
    @classmethod
    def validate_sandbox_output_bytes(cls, value: int) -> int:
        """Ensure sandbox output limit is at least 1 KiB."""
        if value < 1024:
            raise ValueError("SANDBOX_MAX_OUTPUT_BYTES must be >= 1024.")
        return value

    @field_validator(
        "investigation_max_context_chars",
        "source_context_max_chars",
        "regression_test_max_total_chars",
        "regression_test_max_context_chars",
    )
    @classmethod
    def validate_max_context_chars(cls, value: int) -> int:
        """Ensure context size limits are reasonable."""
        if value < 500:
            raise ValueError("Context character limit must be >= 500.")
        return value

    @field_validator("regression_test_max_code_chars")
    @classmethod
    def validate_max_code_chars(cls, value: int) -> int:
        """Ensure generated code length limit is reasonable."""
        if value < 200:
            raise ValueError("REGRESSION_TEST_MAX_CODE_CHARS must be >= 200.")
        return value

    @field_validator("github_max_file_bytes")
    @classmethod
    def validate_github_max_file_bytes(cls, value: int) -> int:
        """Ensure GitHub file size limit is at least 1 KiB."""
        if value < 1024:
            raise ValueError("GITHUB_MAX_FILE_BYTES must be >= 1024.")
        return value

    @property
    def cors_origins_list(self) -> list[str]:
        """Parse comma-separated CORS origins into a clean list."""
        return [
            origin.strip()
            for origin in self.cors_origins.split(",")
            if origin.strip()
        ]


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
