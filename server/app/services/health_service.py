"""Business logic for service health reporting."""

from app.core.config import get_settings
from app.core.database import check_database_status
from app.schemas.health import HealthResponse


def get_health_status() -> HealthResponse:
    """Build the current service and database health snapshot."""
    settings = get_settings()
    database_status = check_database_status()

    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        database=database_status,
    )
