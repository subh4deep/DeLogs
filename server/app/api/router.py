"""Root API router aggregating all route modules."""

from fastapi import APIRouter

from app.api.routes import health, incidents, investigations, logs

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(logs.router)
api_v1_router.include_router(incidents.router)
api_v1_router.include_router(investigations.router)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(api_v1_router)
