"""Isolated sandbox execution package."""

from app.core.config import get_settings
from app.services.sandbox.base import (
    SandboxExecutionRequest,
    SandboxExecutionResult,
    SandboxRunner,
)
from app.services.sandbox.docker_runner import DockerSandboxRunner
from app.services.sandbox.exceptions import (
    SandboxError,
    SandboxUnavailableError,
    UnsupportedRuntimeError,
)


def get_sandbox_runner() -> SandboxRunner:
    """Return the configured Docker sandbox runner."""
    settings = get_settings()
    return DockerSandboxRunner(
        docker_binary=settings.sandbox_docker_binary,
        python_image=settings.sandbox_python_image,
        node_image=settings.sandbox_node_image,
    )


__all__ = [
    "DockerSandboxRunner",
    "SandboxError",
    "SandboxExecutionRequest",
    "SandboxExecutionResult",
    "SandboxRunner",
    "SandboxUnavailableError",
    "UnsupportedRuntimeError",
    "get_sandbox_runner",
]
