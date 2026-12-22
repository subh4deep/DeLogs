"""Opt-in Docker integration tests for the isolated sandbox runner.

Run manually on a host with Docker and built runner images:
    pytest -m docker tests/test_docker_runner_integration.py
"""

import uuid

import pytest

from app.models.enums import TestExecutionStatus
from app.services.sandbox import (
    DockerSandboxRunner,
    SandboxExecutionRequest,
    get_sandbox_runner,
)

pytestmark = pytest.mark.docker


def _require_docker() -> DockerSandboxRunner:
    runner = get_sandbox_runner()
    if not isinstance(runner, DockerSandboxRunner) or not runner.is_available():
        pytest.skip("Docker daemon is not available in this environment.")
    return runner


def test_python_pytest_sandbox_passes_harmless_test() -> None:
    runner = _require_docker()
    req = SandboxExecutionRequest(
        execution_id=str(uuid.uuid4()),
        language="python",
        framework="pytest",
        test_code="def test_addition():\n    assert 2 + 2 == 4\n",
        timeout_seconds=15.0,
        cpus=1.0,
        memory_mb=256,
        pids_limit=64,
        max_output_bytes=16_384,
    )
    result = runner.execute(req)
    assert result.status == TestExecutionStatus.PASSED
    assert result.exit_code == 0


def test_javascript_jest_sandbox_passes_harmless_test() -> None:
    runner = _require_docker()
    req = SandboxExecutionRequest(
        execution_id=str(uuid.uuid4()),
        language="javascript",
        framework="jest",
        test_code="test('adds', () => { expect(2 + 2).toBe(4); });\n",
        timeout_seconds=20.0,
        cpus=1.0,
        memory_mb=256,
        pids_limit=64,
        max_output_bytes=16_384,
    )
    result = runner.execute(req)
    assert result.status == TestExecutionStatus.PASSED
    assert result.exit_code == 0


def test_typescript_jest_sandbox_passes_harmless_test() -> None:
    runner = _require_docker()
    req = SandboxExecutionRequest(
        execution_id=str(uuid.uuid4()),
        language="typescript",
        framework="jest",
        test_code="test('typed adds', () => { const sum: number = 2 + 2; expect(sum).toBe(4); });\n",
        timeout_seconds=25.0,
        cpus=1.0,
        memory_mb=256,
        pids_limit=64,
        max_output_bytes=16_384,
    )
    result = runner.execute(req)
    assert result.status == TestExecutionStatus.PASSED
    assert result.exit_code == 0
