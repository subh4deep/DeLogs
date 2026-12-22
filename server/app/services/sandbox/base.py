"""Abstract interface for isolated regression test execution runners."""

from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.models.enums import TestExecutionStatus


@dataclass(frozen=True)
class SandboxExecutionRequest:
    """Server-constructed execution request (no arbitrary user commands or mounts)."""

    execution_id: str
    language: str
    framework: str
    test_code: str
    timeout_seconds: float
    cpus: float
    memory_mb: int
    pids_limit: int
    max_output_bytes: int


@dataclass(frozen=True)
class SandboxExecutionResult:
    """Outcome captured from an isolated sandbox execution."""

    status: TestExecutionStatus
    exit_code: int | None
    stdout: str
    stderr: str
    duration_ms: int
    error_message: str | None = None
    container_name: str | None = None
    cleanup_attempted: bool = True


class SandboxRunner(ABC):
    """Interface allowing tests to mock the container boundary cleanly."""

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if the sandbox runtime is reachable and ready."""

    @abstractmethod
    def execute(self, request: SandboxExecutionRequest) -> SandboxExecutionResult:
        """Execute test code in isolation and guarantee cleanup on every exit path."""
