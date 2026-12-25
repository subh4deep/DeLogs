"""Root API router aggregating all route modules."""

from fastapi import APIRouter

from app.api.routes import (
    github,
    health,
    incidents,
    investigations,
    logs,
    regression_tests,
    test_executions,
    verifications,
    workflow,
)

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(logs.router)
api_v1_router.include_router(incidents.router)
api_v1_router.include_router(investigations.router)
api_v1_router.include_router(github.router)
api_v1_router.include_router(regression_tests.router)
api_v1_router.include_router(test_executions.router)
api_v1_router.include_router(verifications.router)
api_v1_router.include_router(workflow.router)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(api_v1_router)
