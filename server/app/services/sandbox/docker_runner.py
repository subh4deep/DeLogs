"""Hardened Docker CLI sandbox runner with zero host mounts or secrets.

Security properties enforced per container invocation:
- Fixed trusted runner images mapped strictly server-side from (language, framework).
- Zero host filesystem mounts (-v / --mount never used).
- Zero Docker socket mounts.
- Zero environment secrets passed to the container.
- Disabled network access (--network none).
- Non-root execution (--user 10001:10001).
- Dropped Linux capabilities (--cap-drop ALL).
- Privilege escalation disabled (--security-opt no-new-privileges).
- Read-only root filesystem (--read-only) with size-bounded tmpfs /workspace and /tmp.
- CPU, memory (+ equal memory-swap), PID, and wall-clock timeout limits.
- Byte-bounded stdout and stderr capture.
- Explicit container removal (`docker rm -f`) in a finally block on every exit path.
- Never falls back to executing untrusted test code on the host machine.

Limitations:
Docker containers share the host kernel and are not a substitute for microVM/gVisor
isolation against kernel exploits. A full security review is required before running
untrusted code in a multi-tenant production environment.
"""

import logging
import subprocess
import time
from collections.abc import Mapping

from app.models.enums import TestExecutionStatus
from app.services.sandbox.base import (
    SandboxExecutionRequest,
    SandboxExecutionResult,
    SandboxRunner,
)
from app.services.sandbox.exceptions import (
    SandboxUnavailableError,
    UnsupportedRuntimeError,
)

logger = logging.getLogger(__name__)

_DOCKER_INFRA_EXIT_CODES: frozenset[int] = frozenset({125, 126, 127})
_TRUNCATION_MARKER = "\n... [output truncated]"


def _truncate_output(raw: bytes | str | None, max_bytes: int) -> str:
    """Decode and strictly bound captured stdout/stderr to max_bytes."""
    if raw is None:
        return ""
    data = raw if isinstance(raw, bytes) else raw.encode("utf-8", errors="replace")
    if len(data) <= max_bytes:
        return data.decode("utf-8", errors="replace")

    marker_bytes = _TRUNCATION_MARKER.encode("utf-8")
    budget = max(0, max_bytes - len(marker_bytes))
    clipped = data[:budget].decode("utf-8", errors="replace")
    return f"{clipped}{_TRUNCATION_MARKER}"


def _build_runtime_spec(
    language: str,
    framework: str,
    python_image: str,
    node_image: str,
) -> tuple[str, list[str]]:
    """Map supported (language, framework) pairs to a fixed trusted image and entrypoint args."""
    key = (language.strip().lower(), framework.strip().lower())
    runtime_map: Mapping[tuple[str, str], tuple[str, list[str]]] = {
        ("python", "pytest"): (python_image, []),
        ("javascript", "jest"): (node_image, ["javascript"]),
        ("typescript", "jest"): (node_image, ["typescript"]),
    }
    if key not in runtime_map:
        raise UnsupportedRuntimeError(
            f"Unsupported sandbox execution runtime: '{key[0]}'/'{key[1]}'."
        )
    return runtime_map[key]


class DockerSandboxRunner(SandboxRunner):
    """Executes approved regression tests strictly inside isolated Docker containers."""

    def __init__(
        self,
        *,
        docker_binary: str = "docker",
        python_image: str = "delogs-runner-python:0.1.0",
        node_image: str = "delogs-runner-node:0.1.0",
    ) -> None:
        self._docker_binary = docker_binary
        self._python_image = python_image
        self._node_image = node_image

    def build_docker_command(
        self,
        request: SandboxExecutionRequest,
        container_name: str,
    ) -> list[str]:
        """Construct the fixed, hardened `docker run` argument vector."""
        image, entrypoint_args = _build_runtime_spec(
            request.language,
            request.framework,
            self._python_image,
            self._node_image,
        )
        memory_spec = f"{request.memory_mb}m"
        return [
            self._docker_binary,
            "run",
            "--rm",
            "-i",
            "--name",
            container_name,
            "--network",
            "none",
            "--read-only",
            "--tmpfs",
            "/workspace:rw,noexec,nosuid,nodev,size=16m,uid=10001,gid=10001",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,nodev,size=32m,uid=10001,gid=10001",
            "--user",
            "10001:10001",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--cpus",
            f"{request.cpus}",
            "--memory",
            memory_spec,
            "--memory-swap",
            memory_spec,
            "--pids-limit",
            str(request.pids_limit),
            "--workdir",
            "/workspace",
            image,
            *entrypoint_args,
        ]

    def _cleanup_container(self, container_name: str) -> None:
        """Force-remove the ephemeral container on every exit path."""
        try:
            subprocess.run(
                [self._docker_binary, "rm", "-f", container_name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
        except (FileNotFoundError, OSError, subprocess.SubprocessError):
            logger.warning("Failed best-effort cleanup for container '%s'.", container_name)

    def is_available(self) -> bool:
        """Check whether the Docker CLI and daemon are accessible."""
        try:
            proc = subprocess.run(
                [self._docker_binary, "info", "--format", "{{.ServerVersion}}"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=5,
                check=False,
            )
            return proc.returncode == 0
        except (FileNotFoundError, OSError, subprocess.SubprocessError):
            return False

    def execute(self, request: SandboxExecutionRequest) -> SandboxExecutionResult:
        """Run test code inside a locked-down Docker container and clean up unconditionally."""
        # Validate runtime before touching Docker so unsupported pairs fail immediately.
        _build_runtime_spec(
            request.language,
            request.framework,
            self._python_image,
            self._node_image,
        )

        container_name = f"delogs-sandbox-{request.execution_id}"
        command = self.build_docker_command(request, container_name)
        payload_bytes = request.test_code.encode("utf-8")
        started = time.monotonic()

        try:
            proc = subprocess.run(
                command,
                input=payload_bytes,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=request.timeout_seconds,
                check=False,
            )
        except FileNotFoundError as exc:
            logger.warning("Docker binary '%s' not found.", self._docker_binary)
            raise SandboxUnavailableError("Docker sandbox runner is unavailable.") from exc
        except subprocess.TimeoutExpired as exc:
            duration_ms = max(0, int((time.monotonic() - started) * 1000))
            return SandboxExecutionResult(
                status=TestExecutionStatus.TIMED_OUT,
                exit_code=None,
                stdout=_truncate_output(exc.stdout, request.max_output_bytes),
                stderr=_truncate_output(exc.stderr, request.max_output_bytes),
                duration_ms=duration_ms,
                error_message=f"Execution timed out after {request.timeout_seconds} seconds.",
                container_name=container_name,
                cleanup_attempted=True,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("Docker execution failed (%s).", type(exc).__name__)
            duration_ms = max(0, int((time.monotonic() - started) * 1000))
            return SandboxExecutionResult(
                status=TestExecutionStatus.ERROR,
                exit_code=None,
                stdout="",
                stderr="",
                duration_ms=duration_ms,
                error_message="Docker runtime failed to execute the sandbox container.",
                container_name=container_name,
                cleanup_attempted=True,
            )
        finally:
            self._cleanup_container(container_name)

        duration_ms = max(0, int((time.monotonic() - started) * 1000))
        stdout = _truncate_output(proc.stdout, request.max_output_bytes)
        stderr = _truncate_output(proc.stderr, request.max_output_bytes)
        exit_code = int(proc.returncode)

        if exit_code == 0:
            return SandboxExecutionResult(
                status=TestExecutionStatus.PASSED,
                exit_code=0,
                stdout=stdout,
                stderr=stderr,
                duration_ms=duration_ms,
                container_name=container_name,
                cleanup_attempted=True,
            )

        if exit_code in _DOCKER_INFRA_EXIT_CODES:
            return SandboxExecutionResult(
                status=TestExecutionStatus.ERROR,
                exit_code=exit_code,
                stdout=stdout,
                stderr=stderr,
                duration_ms=duration_ms,
                error_message="Sandbox container runtime error.",
                container_name=container_name,
                cleanup_attempted=True,
            )

        return SandboxExecutionResult(
            status=TestExecutionStatus.FAILED,
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            duration_ms=duration_ms,
            container_name=container_name,
            cleanup_attempted=True,
        )
