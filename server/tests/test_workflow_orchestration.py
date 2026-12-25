"""Orchestration and API router tests for Milestone 10 Step 3 workflow endpoints."""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.routes import workflow as workflow_routes
from app.models.enums import (
    IncidentSeverity,
    IncidentStatus,
    LogLevel,
    RegressionTestStatus,
    RegressionTestType,
    TestExecutionStatus,
    VerificationStatus,
)
from app.models.fix_verification import FixVerification
from app.models.incident import Incident
from app.models.investigation import Investigation
from app.models.log_event import LogEvent
from app.models.project import Project
from app.models.regression_test import RegressionTest
from app.models.test_execution import TestExecution
from app.services.fix_verification_service import FixVerificationService
from app.services.llm import LLMProvider, LLMProviderResult, LLMTimeoutError
from app.services.log_service import DatabaseOperationError
from app.services.sandbox import (
    SandboxExecutionRequest,
    SandboxExecutionResult,
    SandboxRunner,
    SandboxUnavailableError,
)
from app.services.workflow_service import IncidentWorkflowService

_BASE = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)


class _StubLLMProvider(LLMProvider):
    provider_name = "stub-groq"
    model_name = "stub-model"

    def __init__(self, responses: list[dict[str, Any] | Exception]) -> None:
        self._responses = list(responses)
        self.calls: int = 0

    def generate_structured_investigation(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: dict[str, Any],
    ) -> LLMProviderResult:
        self.calls += 1
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return LLMProviderResult(
            parsed_content=item,
            provider=self.provider_name,
            model_name=self.model_name,
        )


class _StubSandboxRunner(SandboxRunner):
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


def _create_incident(
    db: Session,
    project: Project,
    *,
    status: IncidentStatus = IncidentStatus.OPEN,
) -> Incident:
    inc = Incident(
        id=uuid.uuid4(),
        project_id=project.id,
        fingerprint=uuid.uuid4().hex * 2,
        title="Charge failed on timeout",
        description="ZeroDivisionError in app/billing.py:12",
        status=status,
        severity=IncidentSeverity.HIGH,
        first_seen=_BASE,
        last_seen=_BASE,
        occurrence_count=1,
        created_at=_BASE,
        updated_at=_BASE,
    )
    db.add(inc)
    db.commit()
    return inc


def _add_log(db: Session, project: Project, inc: Incident) -> LogEvent:
    log = LogEvent(
        id=uuid.uuid4(),
        project_id=project.id,
        incident_id=inc.id,
        level=LogLevel.ERROR,
        message='File "app/billing.py", line 12, in charge\nValueError: bad amount',
        source="billing",
        timestamp=_BASE,
        event_metadata={},
        created_at=_BASE,
    )
    db.add(log)
    db.commit()
    return log


def _add_investigation(
    db: Session,
    inc: Incident,
    *,
    log_id: uuid.UUID | None = None,
    with_source: bool = True,
    created_at: datetime | None = None,
) -> Investigation:
    ts = created_at or (_BASE + timedelta(minutes=1))
    evidence = (
        [
            {
                "log_event_id": str(log_id),
                "explanation": "Error raised in charge.",
                "relevant_excerpt": "ValueError: bad amount",
            }
        ]
        if log_id is not None
        else []
    )
    source_evidence = (
        [
            {
                "file_path": "app/billing.py",
                "start_line": 1,
                "end_line": 20,
                "explanation": "Stack trace matches charge().",
                "relevant_excerpt": "def charge(amount):\n    if amount <= 0:\n        raise ValueError('bad amount')\n    return 'ok'\n",
            }
        ]
        if with_source
        else []
    )
    inv = Investigation(
        id=uuid.uuid4(),
        incident_id=inc.id,
        summary="Negative or zero amount caused ValueError.",
        root_cause="Missing input guard before charge calculation.",
        suggested_fix="Validate amount > 0 before processing.",
        confidence_score=0.82,
        evidence=evidence,
        source_evidence=source_evidence,
        alternative_causes=[],
        limitations=[],
        created_at=ts,
    )
    db.add(inv)
    db.commit()
    return inv


def _add_test(
    db: Session,
    project: Project,
    inc: Incident,
    inv: Investigation,
    *,
    status: RegressionTestStatus,
) -> RegressionTest:
    rt = RegressionTest(
        id=uuid.uuid4(),
        project_id=project.id,
        incident_id=inc.id,
        investigation_id=inv.id,
        title=f"Guard charge {uuid.uuid4().hex[:6]}",
        description="Rejects non-positive amount",
        language="python",
        framework="pytest",
        test_code=(
            "import pytest\n\n"
            "def test_charge_rejects_zero():\n"
            "    with pytest.raises(ValueError):\n"
            "        charge(0)\n"
        ),
        target_file="app/billing.py",
        target_function="charge",
        test_type=RegressionTestType.REGRESSION,
        expected_behavior="Raises ValueError for zero amount",
        rationale="Matches reported root cause",
        related_log_evidence_ids=[],
        related_source_file_paths=["app/billing.py"],
        status=status,
        created_at=_BASE + timedelta(minutes=2),
        updated_at=_BASE + timedelta(minutes=2),
    )
    db.add(rt)
    db.commit()
    return rt


def _valid_investigation_payload(log_id: uuid.UUID) -> dict[str, Any]:
    return {
        "summary": "Charge failed due to invalid amount.",
        "root_cause": "Missing guard in charge() for non-positive amount.",
        "suggested_fix": "Reject amounts <= 0 before calling processor.",
        "confidence_score": 0.78,
        "evidence": [
            {
                "log_event_id": str(log_id),
                "explanation": "Stack trace recorded ValueError.",
                "relevant_excerpt": "ValueError: bad amount",
            }
        ],
        "source_evidence": [],
        "alternative_causes": [],
        "limitations": ["No GitHub repository connected."],
    }


def _valid_test_generation_payload(log_id: uuid.UUID) -> dict[str, Any]:
    return {
        "test_cases": [
            {
                "title": "Charge rejects non-positive amount",
                "description": "Verifies ValueError is raised when amount <= 0.",
                "language": "python",
                "framework": "pytest",
                "test_code": (
                    "import pytest\n\n"
                    "def test_charge_rejects_non_positive():\n"
                    "    with pytest.raises(ValueError, match='bad amount'):\n"
                    "        charge(0)\n"
                ),
                "target_file": "app/billing.py",
                "target_function": "charge",
                "test_type": "regression",
                "expected_behavior": "charge(0) raises ValueError.",
                "rationale": "Reproduces observed ValueError.",
                "related_log_evidence_ids": [str(log_id)],
                "related_source_file_paths": ["app/billing.py"],
            }
        ]
    }


def test_get_workflow_status_route_and_cross_resource_isolation(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    second_project: Project,
) -> None:
    inc = _create_incident(db_session, test_project)
    _add_log(db_session, test_project, inc)

    resp = client.get(f"/api/v1/projects/{test_project.id}/incidents/{inc.id}/workflow")
    assert resp.status_code == 200
    body = resp.json()
    assert body["workflow_stage"] == "DETECTED"
    assert body["incident_status"] == "OPEN"
    assert body["linked_log_count"] == 1

    # Cross-project and missing IDs return 404 across all three endpoints.
    cross_url = f"/api/v1/projects/{second_project.id}/incidents/{inc.id}/workflow"
    assert client.get(cross_url).status_code == 404
    assert client.post(f"{cross_url}/prepare", json={}).status_code == 404
    assert (
        client.post(
            f"{cross_url}/verify-approved",
            json={"regression_test_id": str(uuid.uuid4())},
        ).status_code
        == 404
    )

    missing_test_resp = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{inc.id}/workflow/verify-approved",
        json={"regression_test_id": str(uuid.uuid4())},
    )
    assert missing_test_resp.status_code == 404


def test_prepare_without_test_generation_and_reuse_without_llm_call(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inc = _create_incident(db_session, test_project)
    log = _add_log(db_session, test_project, inc)

    provider = _StubLLMProvider([_valid_investigation_payload(log.id)])
    monkeypatch.setattr(
        "app.services.investigation_service.get_llm_provider",
        lambda: provider,
    )

    url = f"/api/v1/projects/{test_project.id}/incidents/{inc.id}/workflow/prepare"
    resp1 = client.post(url, json={"generate_tests": False})
    assert resp1.status_code == 201
    body1 = resp1.json()
    assert body1["stage_reached"] == "INVESTIGATED"
    assert body1["investigation_reused"] is False
    assert body1["test_generation_status"] == "NOT_REQUESTED"
    assert body1["generated_tests"] == []
    assert provider.calls == 1
    inv_id = body1["investigation"]["id"]

    # Reuse existing investigation -> HTTP 200, no additional LLM call.
    resp2 = client.post(
        url,
        json={"generate_tests": False, "reuse_latest_investigation": True},
    )
    assert resp2.status_code == 200
    body2 = resp2.json()
    assert body2["investigation_reused"] is True
    assert body2["investigation"]["id"] == inv_id
    assert body2["test_generation_status"] == "NOT_REQUESTED"
    assert provider.calls == 1

    db_session.refresh(inc)
    assert inc.status == IncidentStatus.OPEN


def test_prepare_missing_source_evidence_skips_test_generation(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inc = _create_incident(db_session, test_project)
    log = _add_log(db_session, test_project, inc)
    inv = _add_investigation(db_session, inc, log_id=log.id, with_source=False)

    test_gen_provider = _StubLLMProvider([])
    monkeypatch.setattr(
        "app.services.regression_test_service.get_llm_provider",
        lambda: test_gen_provider,
    )

    resp = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{inc.id}/workflow/prepare",
        json={
            "generate_tests": True,
            "reuse_latest_investigation": True,
            "language": "python",
            "framework": "pytest",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["investigation"]["id"] == str(inv.id)
    assert body["investigation_reused"] is True
    assert body["stage_reached"] == "INVESTIGATED"
    assert body["test_generation_status"] == "SKIPPED_NO_SOURCE_CONTEXT"
    assert body["generated_tests"] == []
    assert body["step_errors"] == []
    assert test_gen_provider.calls == 0


def test_prepare_successful_investigation_and_test_generation(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inc = _create_incident(db_session, test_project)
    log = _add_log(db_session, test_project, inc)
    inv = _add_investigation(db_session, inc, log_id=log.id, with_source=True)

    test_gen_provider = _StubLLMProvider([_valid_test_generation_payload(log.id)])
    monkeypatch.setattr(
        "app.services.regression_test_service.get_llm_provider",
        lambda: test_gen_provider,
    )

    resp = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{inc.id}/workflow/prepare",
        json={
            "generate_tests": True,
            "reuse_latest_investigation": True,
            "language": "python",
            "framework": "pytest",
            "max_test_cases": 1,
        },
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["investigation"]["id"] == str(inv.id)
    assert body["stage_reached"] == "AWAITING_TEST_APPROVAL"
    assert body["test_generation_status"] == "GENERATED"
    assert len(body["generated_tests"]) == 1
    assert body["generated_tests"][0]["status"] == "GENERATED"
    assert "approve_or_reject_tests" in body["next_actions"]
    assert test_gen_provider.calls == 1


def test_prepare_test_generation_failure_preserves_investigation_and_retries_via_reuse(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inc = _create_incident(db_session, test_project)
    log = _add_log(db_session, test_project, inc)

    def _fake_create_investigation(
        db: Session,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
        **_kwargs: Any,
    ) -> Investigation:
        nonlocal create_calls
        create_calls += 1
        return _add_investigation(db, inc, log_id=log.id, with_source=True)

    create_calls = 0
    service = IncidentWorkflowService(investigation_fn=_fake_create_investigation)
    monkeypatch.setattr(workflow_routes, "_get_service", lambda: service)

    failing_provider = _StubLLMProvider(
        [LLMTimeoutError("secret-token=xyz timed out at C:\\internal\\path")]
    )
    monkeypatch.setattr(
        "app.services.regression_test_service.get_llm_provider",
        lambda: failing_provider,
    )

    url = f"/api/v1/projects/{test_project.id}/incidents/{inc.id}/workflow/prepare"
    resp1 = client.post(
        url,
        json={
            "generate_tests": True,
            "reuse_latest_investigation": False,
            "language": "python",
            "framework": "pytest",
        },
    )
    assert resp1.status_code == 200
    body1 = resp1.json()
    assert body1["test_generation_status"] == "FAILED"
    assert body1["investigation_reused"] is False
    assert body1["stage_reached"] == "INVESTIGATED"
    assert len(body1["step_errors"]) == 1
    err = body1["step_errors"][0]
    assert err["step"] == "test_generation"
    assert err["code"] == "LLM_TIMEOUT"
    assert "secret-token" not in err["message"]
    assert "internal" not in err["message"]
    saved_inv_id = body1["investigation"]["id"]
    assert create_calls == 1

    # Retrying with reuse_latest_investigation=True reuses persisted investigation.
    succeeding_provider = _StubLLMProvider([_valid_test_generation_payload(log.id)])
    monkeypatch.setattr(
        "app.services.regression_test_service.get_llm_provider",
        lambda: succeeding_provider,
    )
    resp2 = client.post(
        url,
        json={
            "generate_tests": True,
            "reuse_latest_investigation": True,
            "language": "python",
            "framework": "pytest",
        },
    )
    assert resp2.status_code == 201
    body2 = resp2.json()
    assert body2["investigation_reused"] is True
    assert body2["investigation"]["id"] == saved_inv_id
    assert body2["test_generation_status"] == "GENERATED"
    assert create_calls == 1


def test_prepare_does_not_swallow_database_error_from_test_generation(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inc = _create_incident(db_session, test_project)
    log = _add_log(db_session, test_project, inc)
    _add_investigation(db_session, inc, log_id=log.id, with_source=True)

    class _DbFailTestService:
        def generate_regression_tests(self, *_args: Any, **_kwargs: Any) -> list[RegressionTest]:
            raise DatabaseOperationError("Failed to persist regression tests.")

    monkeypatch.setattr(
        workflow_routes,
        "_get_service",
        lambda: IncidentWorkflowService(regression_test_service=_DbFailTestService()),  # type: ignore[arg-type]
    )

    resp = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{inc.id}/workflow/prepare",
        json={
            "generate_tests": True,
            "reuse_latest_investigation": True,
            "language": "python",
            "framework": "pytest",
        },
    )
    assert resp.status_code == 503


@pytest.mark.parametrize(
    "status_val",
    [RegressionTestStatus.GENERATED, RegressionTestStatus.REJECTED],
)
def test_verify_approved_rejects_unapproved_and_rejected_without_runner_call(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    monkeypatch: pytest.MonkeyPatch,
    status_val: RegressionTestStatus,
) -> None:
    inc = _create_incident(db_session, test_project)
    log = _add_log(db_session, test_project, inc)
    inv = _add_investigation(db_session, inc, log_id=log.id, with_source=True)
    rt = _add_test(db_session, test_project, inc, inv, status=status_val)

    runner = _StubSandboxRunner(
        SandboxExecutionResult(
            status=TestExecutionStatus.PASSED,
            exit_code=0,
            stdout="1 passed",
            stderr="",
            duration_ms=25,
        )
    )
    monkeypatch.setattr(
        "app.services.test_execution_service.get_sandbox_runner",
        lambda: runner,
    )

    resp = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{inc.id}/workflow/verify-approved",
        json={"regression_test_id": str(rt.id)},
    )
    assert resp.status_code == 409
    assert runner.calls == 0


def test_verify_approved_executes_and_verifies_without_resolving_incident(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inc = _create_incident(db_session, test_project, status=IncidentStatus.OPEN)
    log = _add_log(db_session, test_project, inc)
    inv = _add_investigation(db_session, inc, log_id=log.id, with_source=True)
    rt = _add_test(db_session, test_project, inc, inv, status=RegressionTestStatus.APPROVED)

    runner = _StubSandboxRunner(
        SandboxExecutionResult(
            status=TestExecutionStatus.PASSED,
            exit_code=0,
            stdout="1 passed",
            stderr="",
            duration_ms=42,
        )
    )
    monkeypatch.setattr(
        "app.services.test_execution_service.get_sandbox_runner",
        lambda: runner,
    )

    resp = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{inc.id}/workflow/verify-approved",
        json={"regression_test_id": str(rt.id)},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["stage_reached"] == "VERIFIED"
    assert body["execution"]["status"] == "PASSED"
    assert body["verification"] is not None
    assert body["verification"]["status"] == "VERIFIED"
    assert body["verification"]["verification_details"]["production_verified"] is False
    assert body["step_errors"] == []
    assert runner.calls == 1

    db_session.refresh(inc)
    assert inc.status == IncidentStatus.OPEN


def test_verify_approved_docker_unavailable_preserves_error_execution_and_no_retry(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inc = _create_incident(db_session, test_project)
    log = _add_log(db_session, test_project, inc)
    inv = _add_investigation(db_session, inc, log_id=log.id, with_source=True)
    rt = _add_test(db_session, test_project, inc, inv, status=RegressionTestStatus.APPROVED)

    runner = _StubSandboxRunner(SandboxUnavailableError("unix:///var/run/docker.sock down"))
    monkeypatch.setattr(
        "app.services.test_execution_service.get_sandbox_runner",
        lambda: runner,
    )

    resp = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{inc.id}/workflow/verify-approved",
        json={"regression_test_id": str(rt.id)},
    )
    assert resp.status_code == 503
    body = resp.json()
    assert runner.calls == 1
    assert body["execution"]["status"] == "ERROR"
    exec_id = uuid.UUID(body["execution"]["id"])
    assert db_session.execute(select(TestExecution).where(TestExecution.id == exec_id)).scalar_one()
    assert body["verification"] is not None
    assert body["verification"]["status"] == "INCONCLUSIVE"
    assert body["stage_reached"] == "INCONCLUSIVE"
    assert len(body["step_errors"]) == 1
    assert body["step_errors"][0]["code"] == "SANDBOX_UNAVAILABLE"
    assert "docker.sock" not in body["step_errors"][0]["message"]


def test_verify_approved_verification_failure_returns_recovery_action_without_rerun(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inc = _create_incident(db_session, test_project)
    log = _add_log(db_session, test_project, inc)
    inv = _add_investigation(db_session, inc, log_id=log.id, with_source=True)
    rt = _add_test(db_session, test_project, inc, inv, status=RegressionTestStatus.APPROVED)

    runner = _StubSandboxRunner(
        SandboxExecutionResult(
            status=TestExecutionStatus.PASSED,
            exit_code=0,
            stdout="1 passed",
            stderr="",
            duration_ms=30,
        )
    )
    monkeypatch.setattr(
        "app.services.test_execution_service.get_sandbox_runner",
        lambda: runner,
    )

    class _FailingVerificationService(FixVerificationService):
        def verify_execution(self, *_args: Any, **_kwargs: Any) -> FixVerification:
            raise DatabaseOperationError("Failed to persist fix verification.")

    monkeypatch.setattr(
        workflow_routes,
        "_get_service",
        lambda: IncidentWorkflowService(
            fix_verification_service=_FailingVerificationService()
        ),
    )

    resp = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{inc.id}/workflow/verify-approved",
        json={"regression_test_id": str(rt.id)},
    )
    assert resp.status_code == 503
    body = resp.json()
    assert runner.calls == 1
    assert body["execution"]["status"] == "PASSED"
    assert body["verification"] is None
    assert body["stage_reached"] == "EXECUTED"
    assert body["step_errors"][0]["code"] == "VERIFICATION_FAILED"
    expected_recovery = (
        f"POST /api/v1/projects/{test_project.id}/incidents/{inc.id}"
        f"/regression-tests/{rt.id}/executions/{body['execution']['id']}/verify"
    )
    assert expected_recovery in body["next_actions"]
