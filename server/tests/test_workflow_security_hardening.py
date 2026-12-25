"""Security hardening and consistency tests for Milestone 10."""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.routes import workflow as workflow_routes
from app.models.enums import (
    IncidentSeverity,
    IncidentStatus,
    RegressionTestStatus,
    RegressionTestType,
    TestExecutionStatus,
    VerificationStatus,
)
from app.models.fix_verification import FixVerification
from app.models.github_repository import GitHubRepository
from app.models.incident import Incident
from app.models.investigation import Investigation
from app.models.project import Project
from app.models.regression_test import RegressionTest
from app.models.test_execution import TestExecution
from app.schemas.test_execution import MAX_EXECUTION_OUTPUT_CHARS
from app.services.sandbox import (
    SandboxExecutionRequest,
    SandboxExecutionResult,
    SandboxRunner,
    SandboxUnavailableError,
    UnsupportedRuntimeError,
)
from app.services.test_execution_service import (
    PUBLIC_SANDBOX_UNAVAILABLE_MESSAGE,
    PUBLIC_UNSUPPORTED_RUNTIME_MESSAGE,
)
from app.services.workflow_service import IncidentWorkflowService

_BASE = datetime(2026, 12, 25, 14, 0, 0, tzinfo=timezone.utc)


class _StubRunner(SandboxRunner):
    def __init__(self, outcome: SandboxExecutionResult | Exception) -> None:
        self._outcome = outcome
        self.calls: int = 0

    def is_available(self) -> bool:
        return not isinstance(self._outcome, SandboxUnavailableError)

    def execute(self, request: SandboxExecutionRequest) -> SandboxExecutionResult:
        self.calls += 1
        if isinstance(self._outcome, Exception):
            raise self._outcome
        return self._outcome


def _seed_incident_investigation_test(
    db: Session,
    project: Project,
    *,
    source_evidence: list[dict[str, Any]] | None = None,
    with_github: bool = False,
    test_status: RegressionTestStatus = RegressionTestStatus.APPROVED,
    inv_created_at: datetime | None = None,
    test_updated_at: datetime | None = None,
) -> tuple[Incident, Investigation, RegressionTest]:
    inc = Incident(
        id=uuid.uuid4(),
        project_id=project.id,
        fingerprint=uuid.uuid4().hex * 2,
        title="Security test incident",
        description="desc",
        status=IncidentStatus.OPEN,
        severity=IncidentSeverity.HIGH,
        first_seen=_BASE,
        last_seen=_BASE,
        occurrence_count=1,
        created_at=_BASE,
        updated_at=_BASE,
    )
    db.add(inc)
    db.flush()

    if with_github:
        db.add(
            GitHubRepository(
                id=uuid.uuid4(),
                project_id=project.id,
                owner="acme",
                name="payments",
                full_name="acme/payments",
                default_branch="main",
                is_private=True,
                root_path="server",
                repo_url="https://github.com/acme/payments",
                last_commit_sha="b" * 40,
                last_synced_at=_BASE,
                created_at=_BASE,
                updated_at=_BASE,
            )
        )
        db.flush()

    inv_ts = inv_created_at or (_BASE + timedelta(minutes=1))
    inv = Investigation(
        id=uuid.uuid4(),
        incident_id=inc.id,
        summary="Valid summary",
        root_cause="Valid root cause",
        suggested_fix="Fix",
        confidence_score=0.8,
        evidence=[],
        source_evidence=(
            [
                {
                    "file_path": "app/billing.py",
                    "start_line": 1,
                    "end_line": 5,
                    "explanation": "Matched trace",
                    "relevant_excerpt": "def charge(x): return x",
                }
            ]
            if source_evidence is None
            else source_evidence
        ),
        alternative_causes=[],
        limitations=[],
        created_at=inv_ts,
    )
    db.add(inv)
    db.flush()

    rt_ts = test_updated_at or (_BASE + timedelta(minutes=2))
    rt = RegressionTest(
        id=uuid.uuid4(),
        project_id=project.id,
        incident_id=inc.id,
        investigation_id=inv.id,
        title=f"Test {uuid.uuid4().hex[:6]}",
        description="desc",
        language="python",
        framework="pytest",
        test_code="def test_charge():\n    assert charge(1) == 1\n",
        target_file="app/billing.py",
        target_function="charge",
        test_type=RegressionTestType.REGRESSION,
        expected_behavior="returns 1",
        rationale="guards bug",
        related_log_evidence_ids=[],
        related_source_file_paths=["app/billing.py"],
        status=test_status,
        created_at=_BASE + timedelta(minutes=2),
        updated_at=rt_ts,
    )
    db.add(rt)
    db.commit()
    return inc, inv, rt


def test_execution_output_and_error_redacted_across_all_endpoints_without_db_mutation(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    monkeypatch,
) -> None:
    inc, _inv, rt = _seed_incident_investigation_test(db_session, test_project)

    raw_secrets = [
        "gsk_ABCDEFGHIJKLMNOPQRSTUVWXYZ1234",
        "sk-abcdefghijklmnopqrstuvwxyz1234",
        "supersecretvalue",
        "dbpass987",
        r"C:\Users\alice\.env",
        "/etc/passwd",
        "/var/run/docker.sock",
    ]
    dirty_stdout = (
        "API key gsk_ABCDEFGHIJKLMNOPQRSTUVWXYZ1234\n"
        "Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig\n"
        "password=supersecretvalue\n"
        "DATABASE_URL=postgresql+psycopg://admin:dbpass987@db.internal:5432/prod\n"
        r"Read C:\Users\alice\.env and /etc/passwd"
        "\n"
        + ("X" * (MAX_EXECUTION_OUTPUT_CHARS + 500))
    )
    dirty_stderr = (
        "sk-abcdefghijklmnopqrstuvwxyz1234 failed connecting to unix:///var/run/docker.sock"
    )
    dirty_error = r"docker daemon error at C:\Users\alice\docker.sock secret=supersecretvalue"

    runner = _StubRunner(
        SandboxExecutionResult(
            status=TestExecutionStatus.ERROR,
            exit_code=125,
            stdout=dirty_stdout,
            stderr=dirty_stderr,
            duration_ms=40,
            error_message=dirty_error,
        )
    )
    monkeypatch.setattr(
        "app.services.test_execution_service.get_sandbox_runner",
        lambda: runner,
    )

    direct_base = (
        f"/api/v1/projects/{test_project.id}/incidents/{inc.id}/regression-tests/{rt.id}"
    )
    wf_base = f"/api/v1/projects/{test_project.id}/incidents/{inc.id}/workflow"

    def _assert_sanitized_execution(exec_payload: dict[str, Any]) -> None:
        serialized = str(exec_payload)
        for secret in raw_secrets:
            assert secret not in serialized, f"Leaked secret fragment: {secret}"
        assert "[REDACTED_API_KEY]" in exec_payload["stdout"]
        assert "Bearer [REDACTED]" in exec_payload["stdout"]
        assert "password=[REDACTED]" in exec_payload["stdout"]
        assert "[REDACTED]@" in exec_payload["stdout"]
        assert "[truncated]" in exec_payload["stdout"]
        assert "[REDACTED_INFRA]" in exec_payload["stderr"]
        assert (
            exec_payload["error_message"]
            == "Sandbox runtime encountered an internal infrastructure error."
        )

    # 1. Direct POST /execute
    exec_resp = client.post(f"{direct_base}/execute")
    assert exec_resp.status_code == 201
    _assert_sanitized_execution(exec_resp.json())
    exec_id = exec_resp.json()["id"]

    # 2. Direct GET /executions list
    list_resp = client.get(f"{direct_base}/executions")
    assert list_resp.status_code == 200
    _assert_sanitized_execution(list_resp.json()["items"][0])

    # 3. Direct GET /executions/{id}
    detail_resp = client.get(f"{direct_base}/executions/{exec_id}")
    assert detail_resp.status_code == 200
    _assert_sanitized_execution(detail_resp.json())

    # 4. Workflow POST /verify-approved
    wf_verify_resp = client.post(
        f"{wf_base}/verify-approved",
        json={"regression_test_id": str(rt.id)},
    )
    assert wf_verify_resp.status_code == 201
    _assert_sanitized_execution(wf_verify_resp.json()["execution"])

    # 5. Workflow GET /workflow
    wf_status_resp = client.get(wf_base)
    assert wf_status_resp.status_code == 200
    _assert_sanitized_execution(wf_status_resp.json()["latest_execution"])

    # Confirm DB record was NOT modified by API serialization.
    stored = db_session.execute(
        select(TestExecution).where(TestExecution.id == uuid.UUID(exec_id))
    ).scalar_one()
    assert stored.stdout == dirty_stdout
    assert stored.stderr == dirty_stderr
    assert stored.error_message == dirty_error


def test_exception_sanitization_direct_and_workflow_endpoints_and_reload_failure_id(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    monkeypatch,
) -> None:
    inc, _inv, rt = _seed_incident_investigation_test(db_session, test_project)
    direct_url = (
        f"/api/v1/projects/{test_project.id}/incidents/{inc.id}"
        f"/regression-tests/{rt.id}/execute"
    )
    wf_url = f"/api/v1/projects/{test_project.id}/incidents/{inc.id}/workflow/verify-approved"

    leaked_unavail = r"unix:///var/run/docker.sock C:\secret\key.pem token=abc123"
    leaked_runtime = "/opt/internal/runners/secret_cfg.yml"

    # Direct /execute: SandboxUnavailableError -> 503 with stable public detail.
    monkeypatch.setattr(
        "app.services.test_execution_service.get_sandbox_runner",
        lambda: _StubRunner(SandboxUnavailableError(leaked_unavail)),
    )
    resp1 = client.post(direct_url)
    assert resp1.status_code == 503
    assert resp1.json()["detail"] == PUBLIC_SANDBOX_UNAVAILABLE_MESSAGE
    assert "docker.sock" not in resp1.text
    assert "key.pem" not in resp1.text

    # Direct /execute: UnsupportedRuntimeError -> 422 with stable public detail.
    monkeypatch.setattr(
        "app.services.test_execution_service.get_sandbox_runner",
        lambda: _StubRunner(UnsupportedRuntimeError(leaked_runtime)),
    )
    resp2 = client.post(direct_url)
    assert resp2.status_code == 422
    assert resp2.json()["detail"] == PUBLIC_UNSUPPORTED_RUNTIME_MESSAGE
    assert "/opt/internal" not in resp2.text

    # Workflow /verify-approved: UnsupportedRuntimeWithExecutionError -> 422 with persisted ERROR.
    resp3 = client.post(wf_url, json={"regression_test_id": str(rt.id)})
    assert resp3.status_code == 422
    assert resp3.json()["execution"]["status"] == "ERROR"
    assert resp3.json()["step_errors"][0]["code"] == "UNSUPPORTED_RUNTIME"
    assert "/opt/internal" not in resp3.text

    # Workflow /verify-approved: transient reload failure preserves exact execution_id, no leak.
    monkeypatch.setattr(
        "app.services.test_execution_service.get_sandbox_runner",
        lambda: _StubRunner(SandboxUnavailableError(leaked_unavail)),
    )
    svc = IncidentWorkflowService()
    monkeypatch.setattr(svc, "_load_execution_by_id", lambda *_a, **_kw: None)
    monkeypatch.setattr(workflow_routes, "_get_service", lambda: svc)

    resp4 = client.post(wf_url, json={"regression_test_id": str(rt.id)})
    assert resp4.status_code == 503
    body4 = resp4.json()
    assert body4["detail"] == PUBLIC_SANDBOX_UNAVAILABLE_MESSAGE
    assert "docker.sock" not in resp4.text
    assert "execution_id" in body4
    recovered = db_session.execute(
        select(TestExecution).where(TestExecution.id == uuid.UUID(body4["execution_id"]))
    ).scalar_one()
    assert recovered.status == TestExecutionStatus.ERROR
    assert recovered.error_message == PUBLIC_SANDBOX_UNAVAILABLE_MESSAGE


def test_allowed_next_actions_and_github_hint_and_max_test_cases_consistency(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    second_project: Project,
    monkeypatch,
) -> None:
    from app.schemas.workflow import WorkflowRegressionTestCounts, WorkflowStage
    from app.services.workflow_service import _derive_allowed_next_actions

    # 1. Malformed source_evidence must NOT advertise generate_tests in helper,
    #    matching _has_usable_source_evidence used by workflow preparation.
    malformed_inv = Investigation(
        id=uuid.uuid4(),
        incident_id=uuid.uuid4(),
        summary="s",
        root_cause="r",
        source_evidence=[{}, {"file_path": "   "}],
    )
    helper_actions = _derive_allowed_next_actions(
        incident_status=IncidentStatus.OPEN,
        workflow_stage=WorkflowStage.INVESTIGATED,
        latest_investigation=malformed_inv,
        test_counts=WorkflowRegressionTestCounts(
            total=0, generated=0, approved=0, rejected=0
        ),
        latest_execution=None,
        latest_verification=None,
    )
    assert "generate_tests" not in helper_actions

    # Empty source_evidence over HTTP also omits generate_tests.
    inc_no_src, _inv_bad, _rt_bad = _seed_incident_investigation_test(
        db_session,
        test_project,
        source_evidence=[],
        with_github=True,
        test_status=RegressionTestStatus.REJECTED,
    )
    status_resp = client.get(
        f"/api/v1/projects/{test_project.id}/incidents/{inc_no_src.id}/workflow"
    )
    assert status_resp.status_code == 200
    assert "generate_tests" not in status_resp.json()["allowed_next_actions"]

    # 2. With GitHub ALREADY connected, SKIPPED_NO_SOURCE_CONTEXT omits connect_github_repository.
    prep_connected = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{inc_no_src.id}/workflow/prepare",
        json={
            "generate_tests": True,
            "reuse_latest_investigation": True,
            "language": "python",
            "framework": "pytest",
        },
    )
    assert prep_connected.status_code == 200
    assert prep_connected.json()["test_generation_status"] == "SKIPPED_NO_SOURCE_CONTEXT"
    assert "connect_github_repository" not in prep_connected.json()["next_actions"]

    # 3. Without GitHub connected, SKIPPED_NO_SOURCE_CONTEXT suggests connect_github_repository.
    inc_no_gh, _inv_no_gh, _rt_no_gh = _seed_incident_investigation_test(
        db_session,
        second_project,
        source_evidence=[],
        with_github=False,
        test_status=RegressionTestStatus.REJECTED,
    )
    prep_no_gh = client.post(
        f"/api/v1/projects/{second_project.id}/incidents/{inc_no_gh.id}/workflow/prepare",
        json={
            "generate_tests": True,
            "reuse_latest_investigation": True,
            "language": "python",
            "framework": "pytest",
        },
    )
    assert prep_no_gh.status_code == 200
    assert "connect_github_repository" in prep_no_gh.json()["next_actions"]

    # 4. max_test_cases above configured limit (default 5) fails up front with 422
    #    before calling the LLM or persisting any investigation.
    inc_fresh = Incident(
        id=uuid.uuid4(),
        project_id=test_project.id,
        fingerprint=uuid.uuid4().hex * 2,
        title="Limit check incident",
        description="desc",
        status=IncidentStatus.OPEN,
        severity=IncidentSeverity.HIGH,
        first_seen=_BASE,
        last_seen=_BASE,
        occurrence_count=1,
        created_at=_BASE,
        updated_at=_BASE,
    )
    db_session.add(inc_fresh)
    db_session.commit()

    def _boom_llm():
        raise AssertionError("LLM provider must not be called when max_test_cases exceeds limit.")

    monkeypatch.setattr("app.services.investigation_service.get_llm_provider", _boom_llm)
    limit_resp = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{inc_fresh.id}/workflow/prepare",
        json={
            "generate_tests": True,
            "language": "python",
            "framework": "pytest",
            "max_test_cases": 6,
        },
    )
    assert limit_resp.status_code == 422
    inv_count = int(
        db_session.execute(
            select(func.count(Investigation.id)).where(
                Investigation.incident_id == inc_fresh.id
            )
        ).scalar_one()
    )
    assert inv_count == 0

    # Cross-project ownership check still returns 404 even with max_test_cases=6.
    assert (
        client.post(
            f"/api/v1/projects/{second_project.id}/incidents/{inc_fresh.id}/workflow/prepare",
            json={
                "generate_tests": True,
                "language": "python",
                "framework": "pytest",
                "max_test_cases": 6,
            },
        ).status_code
        == 404
    )


def test_approved_test_equal_timestamp_uuid_tie_breaking(
    client: TestClient,
    db_session: Session,
    test_project: Project,
) -> None:
    tie_ts = _BASE + timedelta(minutes=5)
    inc, inv, rt1 = _seed_incident_investigation_test(
        db_session,
        test_project,
        inv_created_at=_BASE + timedelta(minutes=1),
        test_updated_at=_BASE + timedelta(minutes=2),
    )
    ex1 = TestExecution(
        id=uuid.uuid4(),
        regression_test_id=rt1.id,
        project_id=test_project.id,
        status=TestExecutionStatus.PASSED,
        exit_code=0,
        stdout="",
        stderr="",
        duration_ms=10,
        started_at=_BASE + timedelta(minutes=3),
        completed_at=_BASE + timedelta(minutes=3),
        created_at=_BASE + timedelta(minutes=3),
    )
    db_session.add(ex1)
    db_session.flush()

    low_id, high_id = sorted([uuid.uuid4(), uuid.uuid4()])
    fv = FixVerification(
        id=low_id,
        project_id=test_project.id,
        incident_id=inc.id,
        investigation_id=inv.id,
        regression_test_id=rt1.id,
        test_execution_id=ex1.id,
        status=VerificationStatus.VERIFIED,
        summary="Verified",
        verification_details={
            "scope_statement": "Sandbox only",
            "production_verified": False,
            "execution_status": "PASSED",
            "evidence": {
                "execution_status": "PASSED",
                "exit_code": 0,
                "duration_ms": 10,
                "stdout_excerpt": "",
                "stderr_excerpt": "",
                "error_message": None,
                "language": "python",
                "framework": "pytest",
                "target_file": "app/billing.py",
                "target_function": "charge",
                "related_log_evidence_count": 0,
                "related_source_file_count": 1,
                "investigation_confidence_score": 0.8,
            },
            "limitations": [],
        },
        created_at=tie_ts,
    )
    rt_higher = RegressionTest(
        id=high_id,
        project_id=test_project.id,
        incident_id=inc.id,
        investigation_id=inv.id,
        title="Tie break approved test",
        description="desc",
        language="python",
        framework="pytest",
        test_code="def test_charge():\n    assert charge(2) == 2\n",
        target_file="app/billing.py",
        target_function="charge",
        test_type=RegressionTestType.EDGE_CASE,
        expected_behavior="returns 2",
        rationale="tie break",
        related_log_evidence_ids=[],
        related_source_file_paths=["app/billing.py"],
        status=RegressionTestStatus.APPROVED,
        created_at=tie_ts,
        updated_at=tie_ts,
    )
    db_session.add(fv)
    db_session.add(rt_higher)
    db_session.commit()

    # Equal timestamp with approved_test.id > verification.id supersedes VERIFIED.
    url = f"/api/v1/projects/{test_project.id}/incidents/{inc.id}/workflow"
    assert client.get(url).json()["workflow_stage"] == "READY_FOR_EXECUTION"
