"""Automated tests for isolated regression test execution (mocked Docker, real PostgreSQL)."""

import subprocess
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.enums import RegressionTestStatus, RegressionTestType, TestExecutionStatus
from app.models.investigation import Investigation
from app.models.project import Project
from app.models.regression_test import RegressionTest
from app.models.test_execution import TestExecution
from app.services.sandbox import (
    DockerSandboxRunner,
    SandboxExecutionRequest,
    SandboxExecutionResult,
    SandboxRunner,
    SandboxUnavailableError,
    UnsupportedRuntimeError,
)


class FakeSandboxRunner(SandboxRunner):
    """Deterministic test double for SandboxRunner."""

    def __init__(
        self,
        result: SandboxExecutionResult | None = None,
        error: Exception | None = None,
        available: bool = True,
    ) -> None:
        self._result = result
        self._error = error
        self._available = available
        self.requests: list[SandboxExecutionRequest] = []

    def is_available(self) -> bool:
        return self._available

    def execute(self, request: SandboxExecutionRequest) -> SandboxExecutionResult:
        self.requests.append(request)
        if self._error is not None:
            raise self._error
        assert self._result is not None
        return self._result


def _seed_regression_test(
    client: TestClient,
    db_session: Session,
    project: Project,
    *,
    status: RegressionTestStatus = RegressionTestStatus.APPROVED,
    language: str = "python",
    framework: str = "pytest",
    test_code: str = "def test_ok():\n    assert 2 + 2 == 4\n",
) -> tuple[str, str]:
    ts = datetime(2026, 12, 22, 10, 0, 0, tzinfo=timezone.utc).isoformat()
    log_resp = client.post(
        f"/api/v1/projects/{project.id}/logs",
        json={
            "level": "ERROR",
            "message": "RuntimeError: test failure in service",
            "source": "svc",
            "timestamp": ts,
        },
    )
    assert log_resp.status_code == 201
    incident_id = log_resp.json()["incident_id"]

    inv = Investigation(
        id=uuid.uuid4(),
        incident_id=uuid.UUID(incident_id),
        summary="Summary",
        root_cause="Root cause",
        suggested_fix="Suggested fix",
        confidence_score=0.7,
        evidence=[],
        source_evidence=[],
        alternative_causes=[],
        limitations=[],
        created_at=datetime.now(timezone.utc),
    )
    db_session.add(inv)
    db_session.flush()

    now = datetime.now(timezone.utc)
    reg_test = RegressionTest(
        id=uuid.uuid4(),
        project_id=project.id,
        incident_id=uuid.UUID(incident_id),
        investigation_id=inv.id,
        title=f"Test {uuid.uuid4().hex[:8]}",
        description="Regression test fixture",
        language=language,
        framework=framework,
        test_code=test_code,
        target_file="server/app/svc.py",
        target_function="run",
        test_type=RegressionTestType.REGRESSION,
        expected_behavior="Returns expected value",
        rationale="Guards against regression",
        related_log_evidence_ids=[],
        related_source_file_paths=["server/app/svc.py"],
        status=status,
        created_at=now,
        updated_at=now,
    )
    db_session.add(reg_test)
    db_session.commit()
    return incident_id, str(reg_test.id)


def test_only_approved_tests_can_execute(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    monkeypatch,
) -> None:
    runner = FakeSandboxRunner(
        result=SandboxExecutionResult(
            status=TestExecutionStatus.PASSED,
            exit_code=0,
            stdout="1 passed\n",
            stderr="",
            duration_ms=42,
        )
    )
    monkeypatch.setattr(
        "app.services.test_execution_service.get_sandbox_runner",
        lambda: runner,
    )

    for bad_status in (RegressionTestStatus.GENERATED, RegressionTestStatus.REJECTED):
        inc_id, test_id = _seed_regression_test(
            client, db_session, test_project, status=bad_status
        )
        resp = client.post(
            f"/api/v1/projects/{test_project.id}/incidents/{inc_id}/regression-tests/{test_id}/execute"
        )
        assert resp.status_code == 409, f"Expected 409 for {bad_status}"

    assert len(runner.requests) == 0


def test_execute_passed_failed_and_timeout_persisted_and_history_preserved(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    monkeypatch,
) -> None:
    inc_id, test_id = _seed_regression_test(client, db_session, test_project)
    base_url = f"/api/v1/projects/{test_project.id}/incidents/{inc_id}/regression-tests/{test_id}"

    outcomes = [
        SandboxExecutionResult(
            status=TestExecutionStatus.PASSED,
            exit_code=0,
            stdout="1 passed in 0.05s\n",
            stderr="",
            duration_ms=120,
        ),
        SandboxExecutionResult(
            status=TestExecutionStatus.FAILED,
            exit_code=1,
            stdout="1 failed\n",
            stderr="AssertionError\n",
            duration_ms=150,
        ),
        SandboxExecutionResult(
            status=TestExecutionStatus.TIMED_OUT,
            exit_code=None,
            stdout="partial output",
            stderr="",
            duration_ms=30000,
            error_message="Execution timed out after 30.0 seconds.",
        ),
    ]

    created_ids: list[str] = []
    for outcome in outcomes:
        monkeypatch.setattr(
            "app.services.test_execution_service.get_sandbox_runner",
            lambda r=outcome: FakeSandboxRunner(result=r),
        )
        resp = client.post(f"{base_url}/execute")
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["status"] == outcome.status.value
        assert body["exit_code"] == outcome.exit_code
        assert body["started_at"] is not None
        assert body["completed_at"] is not None
        created_ids.append(body["id"])

    # Repeated execution creates distinct records.
    assert len(set(created_ids)) == 3
    db_count = db_session.execute(
        select(func.count(TestExecution.id)).where(
            TestExecution.regression_test_id == uuid.UUID(test_id)
        )
    ).scalar_one()
    assert db_count == 3

    # History endpoint returns newest first with pagination.
    hist = client.get(f"{base_url}/executions", params={"limit": 2, "offset": 0})
    assert hist.status_code == 200
    assert hist.json()["total"] == 3
    assert [item["status"] for item in hist.json()["items"]] == ["TIMED_OUT", "FAILED"]

    # Detail endpoint retrieves specific execution.
    detail = client.get(f"{base_url}/executions/{created_ids[0]}")
    assert detail.status_code == 200
    assert detail.json()["status"] == "PASSED"


def test_docker_unavailable_returns_503_and_records_error_without_host_fallback(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    monkeypatch,
) -> None:
    inc_id, test_id = _seed_regression_test(client, db_session, test_project)
    monkeypatch.setattr(
        "app.services.test_execution_service.get_sandbox_runner",
        lambda: FakeSandboxRunner(error=SandboxUnavailableError("Docker unavailable")),
    )

    resp = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{inc_id}/regression-tests/{test_id}/execute"
    )
    assert resp.status_code == 503

    record = db_session.execute(
        select(TestExecution).where(TestExecution.regression_test_id == uuid.UUID(test_id))
    ).scalar_one()
    assert record.status == TestExecutionStatus.ERROR
    assert record.exit_code is None
    assert "unavailable" in (record.error_message or "").lower()


def test_relationship_validation_returns_404(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    second_project: Project,
) -> None:
    inc_id, test_id = _seed_regression_test(client, db_session, test_project)
    missing = uuid.uuid4()

    assert (
        client.post(
            f"/api/v1/projects/{missing}/incidents/{inc_id}/regression-tests/{test_id}/execute"
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/projects/{second_project.id}/incidents/{inc_id}/regression-tests/{test_id}/execute"
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/projects/{test_project.id}/incidents/{inc_id}/regression-tests/{test_id}/executions/{missing}"
        ).status_code
        == 404
    )


def test_docker_runner_security_flags_and_cleanup_on_success_failure_timeout(monkeypatch) -> None:
    runner = DockerSandboxRunner(
        docker_binary="docker",
        python_image="delogs-runner-python:0.1.0",
        node_image="delogs-runner-node:0.1.0",
    )
    req = SandboxExecutionRequest(
        execution_id="exec-123",
        language="python",
        framework="pytest",
        test_code="def test_ok(): assert 1 + 1 == 2\n",
        timeout_seconds=10.0,
        cpus=1.0,
        memory_mb=256,
        pids_limit=64,
        max_output_bytes=120,
    )

    cmd = runner.build_docker_command(req, "delogs-sandbox-exec-123")
    assert "--network" in cmd and cmd[cmd.index("--network") + 1] == "none"
    assert "--read-only" in cmd
    assert "--user" in cmd and cmd[cmd.index("--user") + 1] == "10001:10001"
    assert "--cap-drop" in cmd and cmd[cmd.index("--cap-drop") + 1] == "ALL"
    assert "--security-opt" in cmd and "no-new-privileges" in cmd
    assert "--cpus" in cmd and cmd[cmd.index("--cpus") + 1] == "1.0"
    assert "--memory" in cmd and cmd[cmd.index("--memory") + 1] == "256m"
    assert "--memory-swap" in cmd and cmd[cmd.index("--memory-swap") + 1] == "256m"
    assert "--pids-limit" in cmd and cmd[cmd.index("--pids-limit") + 1] == "64"
    assert "--rm" in cmd
    # Confirm zero host bind mounts, zero docker socket mounts, zero privileged flags, zero env secrets.
    assert "-v" not in cmd and "--volume" not in cmd and "--mount" not in cmd
    assert "--privileged" not in cmd
    assert "-e" not in cmd and "--env" not in cmd and "--env-file" not in cmd
    assert "docker.sock" not in " ".join(cmd)

    # Verify cleanup runs after success AND output truncation works.
    calls: list[list[str]] = []

    def fake_run_pass(args, **kwargs):
        calls.append(list(args))
        if args[1] == "run":
            return subprocess.CompletedProcess(
                args=args,
                returncode=0,
                stdout=b"A" * 500,
                stderr=b"",
            )
        return subprocess.CompletedProcess(args=args, returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr("app.services.sandbox.docker_runner.subprocess.run", fake_run_pass)
    res_pass = runner.execute(req)
    assert res_pass.status == TestExecutionStatus.PASSED
    assert len(res_pass.stdout.encode("utf-8")) <= req.max_output_bytes
    assert "[output truncated]" in res_pass.stdout
    assert any(c[:3] == ["docker", "rm", "-f"] for c in calls)

    # Verify cleanup runs after non-zero test failure.
    calls.clear()

    def fake_run_fail(args, **kwargs):
        calls.append(list(args))
        if args[1] == "run":
            return subprocess.CompletedProcess(args=args, returncode=1, stdout=b"", stderr=b"fail")
        return subprocess.CompletedProcess(args=args, returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr("app.services.sandbox.docker_runner.subprocess.run", fake_run_fail)
    res_fail = runner.execute(req)
    assert res_fail.status == TestExecutionStatus.FAILED
    assert res_fail.exit_code == 1
    assert any(c[:3] == ["docker", "rm", "-f"] for c in calls)

    # Verify Docker daemon exit code 125 maps to ERROR, not FAILED.
    def fake_run_infra(args, **kwargs):
        if args[1] == "run":
            return subprocess.CompletedProcess(args=args, returncode=125, stdout=b"", stderr=b"err")
        return subprocess.CompletedProcess(args=args, returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr("app.services.sandbox.docker_runner.subprocess.run", fake_run_infra)
    res_infra = runner.execute(req)
    assert res_infra.status == TestExecutionStatus.ERROR
    assert res_infra.exit_code == 125

    # Verify cleanup runs after timeout.
    calls.clear()

    def fake_run_timeout(args, **kwargs):
        calls.append(list(args))
        if args[1] == "run":
            raise subprocess.TimeoutExpired(cmd=args, timeout=10.0, output=b"partial")
        return subprocess.CompletedProcess(args=args, returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr("app.services.sandbox.docker_runner.subprocess.run", fake_run_timeout)
    res_to = runner.execute(req)
    assert res_to.status == TestExecutionStatus.TIMED_OUT
    assert res_to.exit_code is None
    assert any(c[:3] == ["docker", "rm", "-f"] for c in calls)

    # Verify missing docker binary raises SandboxUnavailableError (never host fallback).
    def fake_run_missing(args, **kwargs):
        if args[1] == "run":
            raise FileNotFoundError("docker not found")
        raise FileNotFoundError("docker not found")

    monkeypatch.setattr("app.services.sandbox.docker_runner.subprocess.run", fake_run_missing)
    with pytest.raises(SandboxUnavailableError):
        runner.execute(req)

    # Verify unsupported language/framework rejected before invoking Docker.
    bad_req = SandboxExecutionRequest(
        execution_id="exec-bad",
        language="java",
        framework="junit",
        test_code="class T {}",
        timeout_seconds=10.0,
        cpus=1.0,
        memory_mb=256,
        pids_limit=64,
        max_output_bytes=120,
    )
    with pytest.raises(UnsupportedRuntimeError):
        runner.execute(bad_req)
