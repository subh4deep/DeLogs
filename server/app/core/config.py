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

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: object) -> object:
        """Treat blank DATABASE_URL strings as unconfigured."""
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
