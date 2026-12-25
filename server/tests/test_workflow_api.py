"""End-to-end HTTP API integration tests for DeLogs Milestone 10 workflow endpoints."""

import base64
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest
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
from app.models.incident import Incident
from app.models.investigation import Investigation
from app.models.project import Project
from app.models.regression_test import RegressionTest
from app.models.test_execution import TestExecution
from app.services.fix_verification_service import FixVerificationService
from app.services.github import GitHubClient
from app.services.llm import (
    LLMProvider,
    LLMProviderResult,
    LLMRateLimitError,
    LLMResponseFormatError,
    LLMTimeoutError,
)
from app.services.log_service import DatabaseOperationError
from app.services.sandbox import (
    SandboxExecutionRequest,
    SandboxExecutionResult,
    SandboxRunner,
    SandboxUnavailableError,
)
from app.services.workflow_service import IncidentWorkflowService

_BASE = datetime(2026, 12, 25, 10, 0, 0, tzinfo=timezone.utc)


def _make_github_client() -> GitHubClient:
    files = {
        "server/app/services/billing.py": (
            "def charge_order(amount):\n"
            "    if amount <= 0:\n"
            "        raise ValueError('invalid amount')\n"
            "    return {'status': 'ok', 'amount': amount}\n"
        ),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/repos/acme/payments":
            return httpx.Response(
                200,
                json={
                    "owner": {"login": "acme"},
                    "name": "payments",
                    "full_name": "acme/payments",
                    "default_branch": "main",
                    "private": True,
                    "html_url": "https://github.com/acme/payments",
                },
            )
        if path.startswith("/repos/acme/payments/commits/"):
            return httpx.Response(
                200,
                json={
                    "sha": "a" * 40,
                    "commit": {
                        "message": "fix: guard billing amount",
                        "author": {"name": "Dev", "date": "2026-12-25T09:00:00Z"},
                    },
                },
            )
        if path.startswith("/repos/acme/payments/git/trees/"):
            return httpx.Response(
                200,
                json={
                    "truncated": False,
                    "tree": [
                        {
                            "path": p,
                            "type": "blob",
                            "size": len(c),
                            "sha": f"sha-{idx}",
                        }
                        for idx, (p, c) in enumerate(files.items())
                    ],
                },
            )
        if path.startswith("/repos/acme/payments/contents/"):
            rel_path = path.removeprefix("/repos/acme/payments/contents/")
            if rel_path not in files:
                return httpx.Response(404, json={"message": "Not Found"})
            raw_bytes = files[rel_path].encode("utf-8")
            return httpx.Response(
                200,
                json={
                    "type": "file",
                    "sha": "file-sha-1",
                    "size": len(raw_bytes),
                    "encoding": "base64",
                    "content": base64.b64encode(raw_bytes).decode("ascii"),
                },
            )
        return httpx.Response(404, json={"message": "Not Found"})

    return GitHubClient(
        token="ghp_testtoken1234567890abcdefghij",
        base_url="https://api.github.com",
        timeout_seconds=5.0,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


class _StubLLMProvider(LLMProvider):
    provider_name = "stub-groq"
    model_name = "stub-model"

    def __init__(self, outcomes: list[dict[str, Any] | Exception]) -> None:
        self._outcomes = list(outcomes)
        self.calls: int = 0

    def generate_structured_investigation(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: dict[str, Any],
    ) -> LLMProviderResult:
        self.calls += 1
        item = self._outcomes.pop(0)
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
        self.on_execute: Any = None

    def is_available(self) -> bool:
        return not isinstance(self._outcome, SandboxUnavailableError)

    def execute(self, request: SandboxExecutionRequest) -> SandboxExecutionResult:
        self.calls += 1
        if self.on_execute is not None:
            self.on_execute(request)
        if isinstance(self._outcome, Exception):
            raise self._outcome
        return self._outcome


def _investigation_response(
    log_id: str,
    *,
    with_source: bool = True,
) -> dict[str, Any]:
    return {
        "summary": "Non-positive amount triggered ValueError in charge_order.",
        "root_cause": "Missing validation guard for amount <= 0 in charge_order.",
        "suggested_fix": "Raise ValueError explicitly and validate input before processing.",
        "confidence_score": 0.85,
        "evidence": [
            {
                "log_event_id": log_id,
                "explanation": "Stack trace matches charge_order.",
                "relevant_excerpt": "ValueError: invalid amount",
            }
        ],
        "source_evidence": (
            [
                {
                    "file_path": "server/app/services/billing.py",
                    "start_line": 1,
                    "end_line": 4,
                    "explanation": "Contains charge_order definition matching traceback.",
                    "relevant_excerpt": (
                        "def charge_order(amount):\n"
                        "    if amount <= 0:\n"
                        "        raise ValueError('invalid amount')\n"
                        "    return {'status': 'ok', 'amount': amount}"
                    ),
                }
            ]
            if with_source
            else []
        ),
        "alternative_causes": [],
        "limitations": [],
    }


def _test_gen_response(log_id: str) -> dict[str, Any]:
    return {
        "test_cases": [
            {
                "title": "charge_order rejects non-positive amount",
                "description": "Ensures charge_order raises ValueError when amount <= 0.",
                "language": "python",
                "framework": "pytest",
                "test_code": (
                    "import pytest\n\n"
                    "def test_charge_order_rejects_zero():\n"
                    "    with pytest.raises(ValueError, match='invalid amount'):\n"
                    "        charge_order(0)\n"
                ),
                "target_file": "server/app/services/billing.py",
                "target_function": "charge_order",
                "test_type": "regression",
                "expected_behavior": "Raises ValueError for amount <= 0.",
                "rationale": "Reproduces observed ValueError from incident logs.",
                "related_log_evidence_ids": [log_id],
                "related_source_file_paths": ["server/app/services/billing.py"],
            }
        ]
    }


def _ingest_error_and_get_incident(
    client: TestClient,
    project_id: uuid.UUID,
    *,
    message: str = (
        'File "server/app/services/billing.py", line 3, in charge_order\n'
        "ValueError: invalid amount"
    ),
    source: str = "billing-api",
) -> tuple[str, str]:
    log_resp = client.post(
        f"/api/v1/projects/{project_id}/logs",
        json={
            "level": "ERROR",
            "message": message,
            "source": source,
            "timestamp": _BASE.isoformat(),
            "metadata": {},
        },
    )
    assert log_resp.status_code == 201
    log_id = log_resp.json()["id"]

    inc_resp = client.get(f"/api/v1/projects/{project_id}/incidents")
    assert inc_resp.status_code == 200
    items = inc_resp.json()["items"]
    assert len(items) >= 1
    matching_incident_id = log_resp.json().get("incident_id") or items[0]["id"]
    return log_id, str(matching_incident_id)


def _seed_approved_test(
    client: TestClient,
    project_id: uuid.UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[str, str, str]:
    log_id, incident_id = _ingest_error_and_get_incident(client, project_id)

    gh_client = _make_github_client()
    monkeypatch.setattr(
        "app.services.github_repository_service.get_github_client",
        lambda: gh_client,
    )
    monkeypatch.setattr(
        "app.services.source_context_service.get_github_client",
        lambda: gh_client,
    )
    repo_resp = client.post(
        f"/api/v1/projects/{project_id}/github/repository",
        json={"owner": "acme", "name": "payments"},
    )
    assert repo_resp.status_code == 201

    inv_provider = _StubLLMProvider([_investigation_response(log_id, with_source=True)])
    gen_provider = _StubLLMProvider([_test_gen_response(log_id)])
    monkeypatch.setattr(
        "app.services.investigation_service.get_llm_provider",
        lambda: inv_provider,
    )
    monkeypatch.setattr(
        "app.services.regression_test_service.get_llm_provider",
        lambda: gen_provider,
    )

    prep_resp = client.post(
        f"/api/v1/projects/{project_id}/incidents/{incident_id}/workflow/prepare",
        json={
            "generate_tests": True,
            "language": "python",
            "framework": "pytest",
            "max_test_cases": 1,
        },
    )
    assert prep_resp.status_code == 201
    test_id = prep_resp.json()["generated_tests"][0]["id"]

    approve_resp = client.patch(
        f"/api/v1/projects/{project_id}/incidents/{incident_id}/regression-tests/{test_id}",
        json={"status": "APPROVED"},
    )
    assert approve_resp.status_code == 200
    assert approve_resp.json()["status"] == "APPROVED"
    return log_id, incident_id, test_id


def test_complete_happy_path_from_log_ingestion_to_verified(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1–2. Ingest ERROR log and confirm deterministic incident creation.
    log_id, incident_id = _ingest_error_and_get_incident(client, test_project.id)
    base_url = f"/api/v1/projects/{test_project.id}/incidents/{incident_id}/workflow"

    # 3. GET workflow -> DETECTED.
    snap0 = client.get(base_url)
    assert snap0.status_code == 200
    assert snap0.json()["workflow_stage"] == "DETECTED"
    assert snap0.json()["incident_status"] == "OPEN"
    assert snap0.json()["linked_log_count"] == 1

    # 4. Connect mocked GitHub repository with valid source context.
    gh_client = _make_github_client()
    monkeypatch.setattr(
        "app.services.github_repository_service.get_github_client",
        lambda: gh_client,
    )
    monkeypatch.setattr(
        "app.services.source_context_service.get_github_client",
        lambda: gh_client,
    )
    repo_resp = client.post(
        f"/api/v1/projects/{test_project.id}/github/repository",
        json={"owner": "acme", "name": "payments"},
    )
    assert repo_resp.status_code == 201

    # 5–6. POST workflow/prepare with generate_tests=true.
    inv_provider = _StubLLMProvider([_investigation_response(log_id, with_source=True)])
    gen_provider = _StubLLMProvider([_test_gen_response(log_id)])
    monkeypatch.setattr(
        "app.services.investigation_service.get_llm_provider",
        lambda: inv_provider,
    )
    monkeypatch.setattr(
        "app.services.regression_test_service.get_llm_provider",
        lambda: gen_provider,
    )
    prep_resp = client.post(
        f"{base_url}/prepare",
        json={
            "generate_tests": True,
            "language": "python",
            "framework": "pytest",
            "max_test_cases": 1,
        },
    )
    assert prep_resp.status_code == 201
    prep_body = prep_resp.json()
    assert prep_body["test_generation_status"] == "GENERATED"
    assert prep_body["stage_reached"] == "AWAITING_TEST_APPROVAL"
    inv_id = uuid.UUID(prep_body["investigation"]["id"])
    test_id = prep_body["generated_tests"][0]["id"]
    assert prep_body["generated_tests"][0]["status"] == "GENERATED"
    assert db_session.execute(select(Investigation).where(Investigation.id == inv_id)).scalar_one()
    assert db_session.execute(
        select(RegressionTest).where(RegressionTest.id == uuid.UUID(test_id))
    ).scalar_one()

    # 7. Confirm workflow stage -> AWAITING_TEST_APPROVAL.
    snap1 = client.get(base_url)
    assert snap1.status_code == 200
    assert snap1.json()["workflow_stage"] == "AWAITING_TEST_APPROVAL"
    assert snap1.json()["github_repository"]["full_name"] == "acme/payments"

    # 8–9. verify-approved before approval -> 409, runner not invoked.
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
    blocked_resp = client.post(
        f"{base_url}/verify-approved",
        json={"regression_test_id": test_id},
    )
    assert blocked_resp.status_code == 409
    assert runner.calls == 0

    # 10. PATCH regression test to APPROVED.
    approve_resp = client.patch(
        f"/api/v1/projects/{test_project.id}/incidents/{incident_id}/regression-tests/{test_id}",
        json={"status": "APPROVED"},
    )
    assert approve_resp.status_code == 200
    assert approve_resp.json()["status"] == "APPROVED"

    # 11–14. POST workflow/verify-approved with exit_code=0 -> VERIFIED, production_verified=False.
    verify_resp = client.post(
        f"{base_url}/verify-approved",
        json={"regression_test_id": test_id},
    )
    assert verify_resp.status_code == 201
    verify_body = verify_resp.json()
    assert runner.calls == 1
    assert verify_body["stage_reached"] == "VERIFIED"
    assert verify_body["execution"]["status"] == "PASSED"
    assert verify_body["execution"]["exit_code"] == 0
    assert verify_body["verification"]["status"] == "VERIFIED"
    assert verify_body["verification"]["verification_details"]["production_verified"] is False
    verif_id = uuid.UUID(verify_body["verification"]["id"])
    persisted_verif = db_session.execute(
        select(FixVerification).where(FixVerification.id == verif_id)
    ).scalar_one()
    assert persisted_verif.status == VerificationStatus.VERIFIED

    # 15–16. Incident status unchanged; GET workflow -> VERIFIED.
    persisted_inc = db_session.execute(
        select(Incident).where(Incident.id == uuid.UUID(incident_id))
    ).scalar_one()
    assert persisted_inc.status == IncidentStatus.OPEN

    snap_final = client.get(base_url)
    assert snap_final.status_code == 200
    assert snap_final.json()["workflow_stage"] == "VERIFIED"
    assert snap_final.json()["incident_status"] == "OPEN"
    assert snap_final.json()["execution_count"] == 1
    assert snap_final.json()["verification_count"] == 1


@pytest.mark.parametrize(
    ("exec_status", "exit_code", "expected_verif"),
    [
        (TestExecutionStatus.FAILED, 1, "NOT_VERIFIED"),
        (TestExecutionStatus.TIMED_OUT, None, "INCONCLUSIVE"),
        (TestExecutionStatus.ERROR, None, "INCONCLUSIVE"),
    ],
)
def test_execution_outcome_maps_to_expected_verification_stage(
    client: TestClient,
    test_project: Project,
    monkeypatch: pytest.MonkeyPatch,
    exec_status: TestExecutionStatus,
    exit_code: int | None,
    expected_verif: str,
) -> None:
    _log_id, incident_id, test_id = _seed_approved_test(client, test_project.id, monkeypatch)
    runner = _StubSandboxRunner(
        SandboxExecutionResult(
            status=exec_status,
            exit_code=exit_code,
            stdout="",
            stderr="output",
            duration_ms=50,
            error_message="sandbox issue" if exec_status == TestExecutionStatus.ERROR else None,
        )
    )
    monkeypatch.setattr(
        "app.services.test_execution_service.get_sandbox_runner",
        lambda: runner,
    )

    base_url = f"/api/v1/projects/{test_project.id}/incidents/{incident_id}/workflow"
    resp = client.post(
        f"{base_url}/verify-approved",
        json={"regression_test_id": test_id},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["execution"]["status"] == exec_status.value
    assert body["verification"]["status"] == expected_verif
    assert body["stage_reached"] == expected_verif
    assert client.get(base_url).json()["workflow_stage"] == expected_verif


def test_failure_paths_docker_unavailable_and_verification_persistence_failure(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _log_id, incident_id, test_id = _seed_approved_test(client, test_project.id, monkeypatch)
    base_url = f"/api/v1/projects/{test_project.id}/incidents/{incident_id}/workflow"

    # Docker unavailable after ERROR execution is persisted -> 503 with execution ID + recovery.
    unavailable_runner = _StubSandboxRunner(
        SandboxUnavailableError("unix:///var/run/docker.sock refused")
    )
    monkeypatch.setattr(
        "app.services.test_execution_service.get_sandbox_runner",
        lambda: unavailable_runner,
    )
    resp_unavail = client.post(
        f"{base_url}/verify-approved",
        json={"regression_test_id": test_id},
    )
    assert resp_unavail.status_code == 503
    unavail_body = resp_unavail.json()
    assert unavailable_runner.calls == 1
    assert unavail_body["execution"]["status"] == "ERROR"
    assert unavail_body["verification"]["status"] == "INCONCLUSIVE"
    assert unavail_body["step_errors"][0]["code"] == "SANDBOX_UNAVAILABLE"
    assert "check_sandbox_availability" in unavail_body["next_actions"]
    assert "docker.sock" not in unavail_body["step_errors"][0]["message"]

    # Verification persistence failure after successful execution -> 503 with direct verify link.
    ok_runner = _StubSandboxRunner(
        SandboxExecutionResult(
            status=TestExecutionStatus.PASSED,
            exit_code=0,
            stdout="1 passed",
            stderr="",
            duration_ms=20,
        )
    )
    monkeypatch.setattr(
        "app.services.test_execution_service.get_sandbox_runner",
        lambda: ok_runner,
    )

    class _FailingVerifService(FixVerificationService):
        def verify_execution(self, *_args: Any, **_kwargs: Any) -> FixVerification:
            raise DatabaseOperationError("Failed to persist fix verification.")

    monkeypatch.setattr(
        workflow_routes,
        "_get_service",
        lambda: IncidentWorkflowService(fix_verification_service=_FailingVerifService()),
    )
    resp_verif_fail = client.post(
        f"{base_url}/verify-approved",
        json={"regression_test_id": test_id},
    )
    assert resp_verif_fail.status_code == 503
    fail_body = resp_verif_fail.json()
    assert ok_runner.calls == 1
    exec_id = fail_body["execution"]["id"]
    assert fail_body["verification"] is None
    assert fail_body["stage_reached"] == "EXECUTED"
    assert (
        f"POST /api/v1/projects/{test_project.id}/incidents/{incident_id}"
        f"/regression-tests/{test_id}/executions/{exec_id}/verify"
        in fail_body["next_actions"]
    )
    assert db_session.execute(
        select(TestExecution).where(TestExecution.id == uuid.UUID(exec_id))
    ).scalar_one()


@pytest.mark.parametrize(
    ("llm_exc", "expected_status"),
    [
        (LLMTimeoutError("timed out"), 504),
        (LLMResponseFormatError("invalid json"), 502),
        (LLMRateLimitError("rate limit"), 503),
    ],
)
def test_investigation_llm_failure_returns_error_and_persists_nothing(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    monkeypatch: pytest.MonkeyPatch,
    llm_exc: Exception,
    expected_status: int,
) -> None:
    _log_id, incident_id = _ingest_error_and_get_incident(client, test_project.id)
    inv_provider = _StubLLMProvider([llm_exc])
    monkeypatch.setattr(
        "app.services.investigation_service.get_llm_provider",
        lambda: inv_provider,
    )

    resp = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{incident_id}/workflow/prepare",
        json={"generate_tests": False},
    )
    assert resp.status_code == expected_status
    count = int(
        db_session.execute(
            select(func.count(Investigation.id)).where(
                Investigation.incident_id == uuid.UUID(incident_id)
            )
        ).scalar_one()
    )
    assert count == 0


def test_prepare_partial_failure_reuse_and_missing_source_and_rejected_gate(
    client: TestClient,
    test_project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Part A: Missing source context skips test generation with no test-gen LLM call.
    log_id_no_src, inc_no_src = _ingest_error_and_get_incident(
        client,
        test_project.id,
        message="Database pool timeout without stack trace",
        source="worker-a",
    )
    inv_no_src = _StubLLMProvider([_investigation_response(log_id_no_src, with_source=False)])
    gen_never = _StubLLMProvider([])
    monkeypatch.setattr(
        "app.services.investigation_service.get_llm_provider",
        lambda: inv_no_src,
    )
    monkeypatch.setattr(
        "app.services.regression_test_service.get_llm_provider",
        lambda: gen_never,
    )
    resp_skip = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{inc_no_src}/workflow/prepare",
        json={
            "generate_tests": True,
            "language": "python",
            "framework": "pytest",
        },
    )
    assert resp_skip.status_code == 200
    assert resp_skip.json()["test_generation_status"] == "SKIPPED_NO_SOURCE_CONTEXT"
    assert gen_never.calls == 0

    # Part B: Test-gen failure after investigation succeeds -> 200 partial; retry reuses investigation.
    log_id, inc_id = _ingest_error_and_get_incident(
        client,
        test_project.id,
        message='File "server/app/services/billing.py", line 3, in charge_order\nRuntimeError: boom',
        source="billing-b",
    )
    gh_client = _make_github_client()
    monkeypatch.setattr(
        "app.services.github_repository_service.get_github_client",
        lambda: gh_client,
    )
    monkeypatch.setattr(
        "app.services.source_context_service.get_github_client",
        lambda: gh_client,
    )
    assert (
        client.post(
            f"/api/v1/projects/{test_project.id}/github/repository",
            json={"owner": "acme", "name": "payments"},
        ).status_code
        == 201
    )

    inv_once = _StubLLMProvider([_investigation_response(log_id, with_source=True)])
    gen_fail_then_ok = _StubLLMProvider(
        [LLMTimeoutError("provider timeout"), _test_gen_response(log_id)]
    )
    monkeypatch.setattr(
        "app.services.investigation_service.get_llm_provider",
        lambda: inv_once,
    )
    monkeypatch.setattr(
        "app.services.regression_test_service.get_llm_provider",
        lambda: gen_fail_then_ok,
    )
    prep_url = f"/api/v1/projects/{test_project.id}/incidents/{inc_id}/workflow/prepare"
    resp_partial = client.post(
        prep_url,
        json={"generate_tests": True, "language": "python", "framework": "pytest"},
    )
    assert resp_partial.status_code == 200
    partial_body = resp_partial.json()
    assert partial_body["test_generation_status"] == "FAILED"
    assert inv_once.calls == 1
    saved_inv_id = partial_body["investigation"]["id"]

    resp_retry = client.post(
        prep_url,
        json={
            "generate_tests": True,
            "reuse_latest_investigation": True,
            "language": "python",
            "framework": "pytest",
        },
    )
    assert resp_retry.status_code == 201
    assert resp_retry.json()["investigation_reused"] is True
    assert resp_retry.json()["investigation"]["id"] == saved_inv_id
    assert inv_once.calls == 1
    test_id = resp_retry.json()["generated_tests"][0]["id"]

    # Reject test -> verify-approved returns 409 with zero runner calls.
    runner = _StubSandboxRunner(
        SandboxExecutionResult(
            status=TestExecutionStatus.PASSED,
            exit_code=0,
            stdout="",
            stderr="",
            duration_ms=1,
        )
    )
    monkeypatch.setattr(
        "app.services.test_execution_service.get_sandbox_runner",
        lambda: runner,
    )
    assert (
        client.patch(
            f"/api/v1/projects/{test_project.id}/incidents/{inc_id}/regression-tests/{test_id}",
            json={"status": "REJECTED"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/projects/{test_project.id}/incidents/{inc_id}/workflow/verify-approved",
            json={"regression_test_id": test_id},
        ).status_code
        == 409
    )
    assert runner.calls == 0


def test_isolation_validation_and_non_incident_logs(
    client: TestClient,
    test_project: Project,
    second_project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # INFO and WARNING logs never create incidents.
    for lvl in ("INFO", "WARNING"):
        resp = client.post(
            f"/api/v1/projects/{test_project.id}/logs",
            json={
                "level": lvl,
                "message": f"Harmless {lvl} log",
                "source": "api",
                "timestamp": _BASE.isoformat(),
                "metadata": {},
            },
        )
        assert resp.status_code == 201
    assert client.get(f"/api/v1/projects/{test_project.id}/incidents").json()["total"] == 0

    _log_id, inc_a = _ingest_error_and_get_incident(
        client, test_project.id, message="Error A", source="svc-a"
    )
    _log_id_b, inc_b, test_b = _seed_approved_test(client, second_project.id, monkeypatch)
    # Also create a second incident in test_project for same-project cross-incident check.
    _log_id_2, inc_2 = _ingest_error_and_get_incident(
        client, test_project.id, message="Error B", source="svc-b"
    )
    assert inc_a != inc_2
    # Regression test belonging to another incident in the same project -> 404.
    _l_same, inc_same, test_same_proj = _seed_approved_test(
        client, test_project.id, monkeypatch
    )
    assert inc_same != inc_a
    assert (
        client.post(
            f"/api/v1/projects/{test_project.id}/incidents/{inc_a}/workflow/verify-approved",
            json={"regression_test_id": test_same_proj},
        ).status_code
        == 404
    )

    # Unknown project / unknown incident / cross-project incident -> 404.
    unknown_pid = uuid.uuid4()
    unknown_iid = uuid.uuid4()
    for path in (
        f"/api/v1/projects/{unknown_pid}/incidents/{inc_a}/workflow",
        f"/api/v1/projects/{test_project.id}/incidents/{unknown_iid}/workflow",
        f"/api/v1/projects/{second_project.id}/incidents/{inc_a}/workflow",
    ):
        assert client.get(path).status_code == 404
        assert client.post(f"{path}/prepare", json={}).status_code == 404
        assert (
            client.post(
                f"{path}/verify-approved",
                json={"regression_test_id": str(uuid.uuid4())},
            ).status_code
            == 404
        )

    # Regression test from another project/incident -> 404.
    assert (
        client.post(
            f"/api/v1/projects/{test_project.id}/incidents/{inc_a}/workflow/verify-approved",
            json={"regression_test_id": test_b},
        ).status_code
        == 404
    )

    # Invalid fields and unsupported language/framework -> 422.
    wf_url = f"/api/v1/projects/{test_project.id}/incidents/{inc_a}/workflow"
    assert client.post(f"{wf_url}/prepare", json={"unknown_field": True}).status_code == 422
    assert (
        client.post(
            f"{wf_url}/prepare",
            json={"generate_tests": True, "language": "python", "framework": "jest"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"{wf_url}/prepare",
            json={"generate_tests": True, "language": "ruby", "framework": "rspec"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"{wf_url}/prepare",
            json={"max_test_cases": 21},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"{wf_url}/verify-approved",
            json={"regression_test_id": test_b, "extra": 1},
        ).status_code
        == 422
    )


def test_stale_state_multiple_executions_and_uuid_tie_breaking_via_http(
    client: TestClient,
    db_session: Session,
    test_project: Project,
) -> None:
    inc = Incident(
        id=uuid.uuid4(),
        project_id=test_project.id,
        fingerprint=uuid.uuid4().hex * 2,
        title="Timeout",
        description="desc",
        status=IncidentStatus.INVESTIGATING,
        severity=IncidentSeverity.HIGH,
        first_seen=_BASE,
        last_seen=_BASE,
        occurrence_count=1,
        created_at=_BASE,
        updated_at=_BASE,
    )
    inv1 = Investigation(
        id=uuid.uuid4(),
        incident_id=inc.id,
        summary="s1",
        root_cause="r1",
        suggested_fix="f1",
        confidence_score=0.7,
        evidence=[],
        source_evidence=[
            {
                "file_path": "app/a.py",
                "start_line": 1,
                "end_line": 2,
                "explanation": "match",
                "relevant_excerpt": "def f(): pass",
            }
        ],
        alternative_causes=[],
        limitations=[],
        created_at=_BASE + timedelta(minutes=1),
    )
    rt1 = RegressionTest(
        id=uuid.uuid4(),
        project_id=test_project.id,
        incident_id=inc.id,
        investigation_id=inv1.id,
        title="t1",
        description="d1",
        language="python",
        framework="pytest",
        test_code="def test_a():\n    assert f() == 1\n",
        target_file="app/a.py",
        target_function="f",
        test_type=RegressionTestType.REGRESSION,
        expected_behavior="1",
        rationale="ok",
        related_log_evidence_ids=[],
        related_source_file_paths=["app/a.py"],
        status=RegressionTestStatus.APPROVED,
        created_at=_BASE + timedelta(minutes=2),
        updated_at=_BASE + timedelta(minutes=2),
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
    fv1 = FixVerification(
        id=uuid.uuid4(),
        project_id=test_project.id,
        incident_id=inc.id,
        investigation_id=inv1.id,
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
                "target_file": "app/a.py",
                "target_function": "f",
                "related_log_evidence_count": 0,
                "related_source_file_count": 1,
                "investigation_confidence_score": 0.7,
            },
            "limitations": [],
        },
        created_at=_BASE + timedelta(minutes=4),
    )
    db_session.add(inc)
    db_session.flush()
    db_session.add(inv1)
    db_session.flush()
    db_session.add(rt1)
    db_session.flush()
    db_session.add(ex1)
    db_session.flush()
    db_session.add(fv1)
    db_session.commit()

    url = f"/api/v1/projects/{test_project.id}/incidents/{inc.id}/workflow"
    assert client.get(url).json()["workflow_stage"] == "VERIFIED"

    # Newer execution for same test supersedes stale VERIFIED -> EXECUTED.
    ex2 = TestExecution(
        id=uuid.uuid4(),
        regression_test_id=rt1.id,
        project_id=test_project.id,
        status=TestExecutionStatus.FAILED,
        exit_code=1,
        stdout="",
        stderr="fail",
        duration_ms=15,
        started_at=_BASE + timedelta(minutes=5),
        completed_at=_BASE + timedelta(minutes=5),
        created_at=_BASE + timedelta(minutes=5),
    )
    db_session.add(ex2)
    db_session.commit()
    snap_ex2 = client.get(url).json()
    assert snap_ex2["workflow_stage"] == "EXECUTED"
    assert snap_ex2["execution_count"] == 2
    assert snap_ex2["latest_execution"]["id"] == str(ex2.id)
    assert snap_ex2["incident_status"] == "INVESTIGATING"

    # Equal-timestamp tie-breaking picks max UUID deterministically.
    tie_ts = _BASE + timedelta(minutes=6)
    ex_tie_a = TestExecution(
        id=uuid.uuid4(),
        regression_test_id=rt1.id,
        project_id=test_project.id,
        status=TestExecutionStatus.PASSED,
        exit_code=0,
        stdout="",
        stderr="",
        duration_ms=5,
        started_at=tie_ts,
        completed_at=tie_ts,
        created_at=tie_ts,
    )
    ex_tie_b = TestExecution(
        id=uuid.uuid4(),
        regression_test_id=rt1.id,
        project_id=test_project.id,
        status=TestExecutionStatus.PASSED,
        exit_code=0,
        stdout="",
        stderr="",
        duration_ms=5,
        started_at=tie_ts,
        completed_at=tie_ts,
        created_at=tie_ts,
    )
    db_session.add_all([ex_tie_a, ex_tie_b])
    db_session.commit()
    assert client.get(url).json()["latest_execution"]["id"] == str(max(ex_tie_a.id, ex_tie_b.id))

    # Newer investigation supersedes stale verification/execution -> INVESTIGATED.
    inv2 = Investigation(
        id=uuid.uuid4(),
        incident_id=inc.id,
        summary="s2",
        root_cause="r2",
        suggested_fix="f2",
        confidence_score=0.9,
        evidence=[],
        source_evidence=[],
        alternative_causes=[],
        limitations=[],
        created_at=_BASE + timedelta(minutes=7),
    )
    db_session.add(inv2)
    db_session.commit()
    snap_inv2 = client.get(url).json()
    assert snap_inv2["workflow_stage"] == "INVESTIGATED"
    assert snap_inv2["latest_investigation"]["id"] == str(inv2.id)

    # Newly APPROVED unexecuted test supersedes stale state -> READY_FOR_EXECUTION.
    rt2 = RegressionTest(
        id=uuid.uuid4(),
        project_id=test_project.id,
        incident_id=inc.id,
        investigation_id=inv2.id,
        title="t2",
        description="d2",
        language="python",
        framework="pytest",
        test_code="def test_b():\n    assert f() == 2\n",
        target_file="app/a.py",
        target_function="f",
        test_type=RegressionTestType.EDGE_CASE,
        expected_behavior="2",
        rationale="ok",
        related_log_evidence_ids=[],
        related_source_file_paths=["app/a.py"],
        status=RegressionTestStatus.APPROVED,
        created_at=_BASE + timedelta(minutes=8),
        updated_at=_BASE + timedelta(minutes=8),
    )
    db_session.add(rt2)
    db_session.commit()
    assert client.get(url).json()["workflow_stage"] == "READY_FOR_EXECUTION"


def test_concurrent_error_execution_recovery_returns_exact_execution_id(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression test: concurrent ERROR execution cannot be hijacked by Request A."""
    _log_id, incident_id, test_id = _seed_approved_test(client, test_project.id, monkeypatch)

    concurrent_exec_id = uuid.uuid4()

    def _inject_newer_concurrent_execution(_req: SandboxExecutionRequest) -> None:
        # Simulate Request B committing a newer ERROR execution for the same test
        # while Request A is executing and about to raise SandboxUnavailableError.
        future_ts = datetime.now(timezone.utc) + timedelta(seconds=5)
        db_session.add(
            TestExecution(
                id=concurrent_exec_id,
                regression_test_id=uuid.UUID(test_id),
                project_id=test_project.id,
                status=TestExecutionStatus.ERROR,
                error_message="Simulated concurrent execution failure.",
                stdout="",
                stderr="",
                created_at=future_ts,
                started_at=future_ts,
                completed_at=future_ts,
            )
        )
        db_session.commit()

    runner = _StubSandboxRunner(SandboxUnavailableError("docker daemon unavailable"))
    runner.on_execute = _inject_newer_concurrent_execution
    monkeypatch.setattr(
        "app.services.test_execution_service.get_sandbox_runner",
        lambda: runner,
    )

    resp = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{incident_id}/workflow/verify-approved",
        json={"regression_test_id": test_id},
    )
    assert resp.status_code == 503
    body = resp.json()
    returned_exec_id = uuid.UUID(body["execution"]["id"])
    assert returned_exec_id != concurrent_exec_id
    assert body["verification"]["test_execution_id"] == str(returned_exec_id)
    assert body["step_errors"][0]["code"] == "SANDBOX_UNAVAILABLE"
