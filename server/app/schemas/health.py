"""Pydantic schemas for health check responses."""

from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Response payload for the service health endpoint."""

    status: Literal["ok"]
    service: str
    version: str
    environment: str
    database: Literal["connected", "unavailable", "unconfigured"]
