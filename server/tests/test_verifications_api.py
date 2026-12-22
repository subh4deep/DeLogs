"""Automated tests for the deterministic Fix Verification Engine against PostgreSQL."""

import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.enums import (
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
from app.services.fix_verification_service import evaluate_verification_outcome


def _seed_chain(
    client: TestClient,
    db_session: Session,
    project: Project,
    *,
    test_status: RegressionTestStatus = RegressionTestStatus.APPROVED,
    execution_status: TestExecutionStatus = TestExecutionStatus.PASSED,
    exit_code: int | None = 0,
    stdout: str = "1 passed in 0.05s\n",
    stderr: str = "",
    error_message: str | None = None,
    with_evidence: bool = True,
) -> tuple[str, str, str, str]:
    ts = datetime(2026, 12, 22, 18, 0, 0, tzinfo=timezone.utc).isoformat()
    log_resp = client.post(
        f"/api/v1/projects/{project.id}/logs",
        json={
            "level": "ERROR",
            "message": "RuntimeError: DB pool exhausted in charge_order",
            "source": "billing-api",
            "timestamp": ts,
        },
    )
    assert log_resp.status_code == 201
    log_id = log_resp.json()["id"]
    incident_id = log_resp.json()["incident_id"]

    inv = Investigation(
        id=uuid.uuid4(),
        incident_id=uuid.UUID(incident_id),
        summary="DB connection pool exhaustion.",
        root_cause="Connections not closed on exception.",
        suggested_fix="Wrap session in context manager.",
        confidence_score=0.78,
        evidence=(
            [
                {
                    "log_event_id": log_id,
                    "explanation": "Indicates pool exhaustion.",
                    "relevant_excerpt": "DB pool exhausted",
                }
            ]
            if with_evidence
            else []
        ),
        source_evidence=(
            [
                {
                    "file_path": "server/app/services/billing.py",
                    "start_line": 10,
                    "end_line": 20,
                    "explanation": "Matched stack trace path.",
                    "relevant_excerpt": "def charge_order(): pass",
                }
            ]
            if with_evidence
            else []
        ),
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
        title=f"Verify {uuid.uuid4().hex[:8]}",
        description="Ensures session closes on error.",
        language="python",
        framework="pytest",
        test_code="def test_closes():\n    assert charge_order() == 'closed'\n",
        target_file="server/app/services/billing.py",
        target_function="charge_order",
        test_type=RegressionTestType.REGRESSION,
        expected_behavior="DB session closes on error.",
        rationale="Prevents pool exhaustion.",
        related_log_evidence_ids=[log_id] if with_evidence else [],
        related_source_file_paths=["server/app/services/billing.py"] if with_evidence else [],
        status=test_status,
        created_at=now,
        updated_at=now,
    )
    db_session.add(reg_test)
    db_session.flush()

    execution = TestExecution(
        id=uuid.uuid4(),
        regression_test_id=reg_test.id,
        project_id=project.id,
        status=execution_status,
        exit_code=exit_code,
        stdout=stdout,
        stderr=stderr,
        duration_ms=120,
        error_message=error_message,
        started_at=now,
        completed_at=now,
        created_at=now,
    )
    db_session.add(execution)
    db_session.commit()
    return incident_id, str(inv.id), str(reg_test.id), str(execution.id)


@pytest.mark.parametrize(
    ("exec_status", "exit_code", "expected_verif"),
    [
        (TestExecutionStatus.PASSED, 0, VerificationStatus.VERIFIED),
        (TestExecutionStatus.FAILED, 1, VerificationStatus.NOT_VERIFIED),
        (TestExecutionStatus.ERROR, 125, VerificationStatus.INCONCLUSIVE),
        (TestExecutionStatus.TIMED_OUT, None, VerificationStatus.INCONCLUSIVE),
        (TestExecutionStatus.QUEUED, None, VerificationStatus.INCONCLUSIVE),
        (TestExecutionStatus.RUNNING, None, VerificationStatus.INCONCLUSIVE),
    ],
)
def test_deterministic_verification_rules_and_incident_unchanged(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    exec_status: TestExecutionStatus,
    exit_code: int | None,
    expected_verif: VerificationStatus,
) -> None:
    inc_id, inv_id, test_id, exec_id = _seed_chain(
        client,
        db_session,
        test_project,
        execution_status=exec_status,
        exit_code=exit_code,
        stdout="output token=gsk_should_be_redacted_1234567890",
        error_message=(
            "Failed talking to delogs-sandbox-abc123 via docker.sock"
            if exec_status == TestExecutionStatus.ERROR
            else None
        ),
    )

    resp = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{inc_id}"
        f"/regression-tests/{test_id}/executions/{exec_id}/verify"
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["status"] == expected_verif.value
    assert body["incident_id"] == inc_id
    assert body["investigation_id"] == inv_id
    assert body["regression_test_id"] == test_id
    assert body["test_execution_id"] == exec_id
    assert body["verification_details"]["production_verified"] is False
    assert body["verification_details"]["execution_status"] == exec_status.value
    assert "production" in body["verification_details"]["scope_statement"].lower()
    assert "sandbox" in body["verification_details"]["scope_statement"].lower()
    # Secrets and internal Docker details must never leak into reports.
    assert "gsk_should_be_redacted_1234567890" not in resp.text
    assert "docker.sock" not in resp.text
    assert "delogs-sandbox-abc123" not in resp.text

    # Incident status must NEVER change automatically.
    incident = db_session.execute(
        select(Incident).where(Incident.id == uuid.UUID(inc_id))
    ).scalar_one()
    assert incident.status == IncidentStatus.OPEN


def test_missing_supporting_evidence_produces_inconclusive(
    client: TestClient,
    db_session: Session,
    test_project: Project,
) -> None:
    inc_id, _, test_id, exec_id = _seed_chain(
        client,
        db_session,
        test_project,
        execution_status=TestExecutionStatus.PASSED,
        exit_code=0,
        with_evidence=False,
    )
    resp = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{inc_id}"
        f"/regression-tests/{test_id}/executions/{exec_id}/verify"
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["status"] == "INCONCLUSIVE"
    assert "evidence" in body["summary"].lower()


def test_unapproved_regression_test_rejected_with_409(
    client: TestClient,
    db_session: Session,
    test_project: Project,
) -> None:
    for bad_status in (RegressionTestStatus.GENERATED, RegressionTestStatus.REJECTED):
        inc_id, _, test_id, exec_id = _seed_chain(
            client,
            db_session,
            test_project,
            test_status=bad_status,
        )
        resp = client.post(
            f"/api/v1/projects/{test_project.id}/incidents/{inc_id}"
            f"/regression-tests/{test_id}/executions/{exec_id}/verify"
        )
        assert resp.status_code == 409


def test_missing_and_cross_resource_relationships_return_404(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    second_project: Project,
) -> None:
    inc_id, _, test_id, exec_id = _seed_chain(client, db_session, test_project)
    other_inc_id, _, _, _ = _seed_chain(client, db_session, second_project)
    missing = uuid.uuid4()

    # Missing execution -> 404
    assert (
        client.post(
            f"/api/v1/projects/{test_project.id}/incidents/{inc_id}"
            f"/regression-tests/{test_id}/executions/{missing}/verify"
        ).status_code
        == 404
    )
    # Wrong project -> 404
    assert (
        client.post(
            f"/api/v1/projects/{second_project.id}/incidents/{inc_id}"
            f"/regression-tests/{test_id}/executions/{exec_id}/verify"
        ).status_code
        == 404
    )
    # Wrong incident -> 404
    assert (
        client.post(
            f"/api/v1/projects/{test_project.id}/incidents/{other_inc_id}"
            f"/regression-tests/{test_id}/executions/{exec_id}/verify"
        ).status_code
        == 404
    )
    # Execution belonging to a different approved test in the same project -> 404
    _, _, _, other_exec_id = _seed_chain(client, db_session, test_project)
    assert (
        client.post(
            f"/api/v1/projects/{test_project.id}/incidents/{inc_id}"
            f"/regression-tests/{test_id}/executions/{other_exec_id}/verify"
        ).status_code
        == 404
    )


def test_missing_investigation_evaluates_to_inconclusive() -> None:
    status_val, summary, limitations = evaluate_verification_outcome(
        TestExecutionStatus.PASSED,
        exit_code=0,
        has_investigation=False,
        has_supporting_evidence=False,
    )
    assert status_val == VerificationStatus.INCONCLUSIVE
    assert "missing" in summary.lower()
    assert any("missing" in item.lower() for item in limitations)


@pytest.mark.parametrize(
    ("bad_evidence", "bad_source"),
    [
        ([{}], []),
        ([None], []),
        ([""], []),
        (["   "], []),
        ([], [{}]),
        ([], [None]),
        ([], [""]),
        ([], ["   "]),
        ([{"log_event_id": "not-a-uuid", "explanation": "ok", "relevant_excerpt": "ok"}], []),
        ([], [{"file_path": "a.py", "start_line": 5, "end_line": 2, "explanation": "x", "relevant_excerpt": "y"}]),
    ],
)
def test_malformed_evidence_returns_inconclusive(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    bad_evidence: list,
    bad_source: list,
) -> None:
    inc_id, inv_id, test_id, exec_id = _seed_chain(
        client,
        db_session,
        test_project,
        execution_status=TestExecutionStatus.PASSED,
        exit_code=0,
    )
    inv = db_session.execute(
        select(Investigation).where(Investigation.id == uuid.UUID(inv_id))
    ).scalar_one()
    inv.evidence = bad_evidence
    inv.source_evidence = bad_source
    db_session.commit()

    resp = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{inc_id}"
        f"/regression-tests/{test_id}/executions/{exec_id}/verify"
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["status"] == "INCONCLUSIVE"
    assert body["verification_details"]["evidence"]["related_log_evidence_count"] == 0
    assert body["verification_details"]["evidence"]["related_source_file_count"] == 0


def test_valid_log_only_and_source_only_evidence_verify(
    client: TestClient,
    db_session: Session,
    test_project: Project,
) -> None:
    # Valid log evidence only -> VERIFIED
    inc1, inv1_id, test1, exec1 = _seed_chain(
        client, db_session, test_project, execution_status=TestExecutionStatus.PASSED, exit_code=0
    )
    inv1 = db_session.execute(
        select(Investigation).where(Investigation.id == uuid.UUID(inv1_id))
    ).scalar_one()
    inv1.source_evidence = []
    db_session.commit()

    r_log = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{inc1}"
        f"/regression-tests/{test1}/executions/{exec1}/verify"
    )
    assert r_log.status_code == 201
    assert r_log.json()["status"] == "VERIFIED"
    assert r_log.json()["verification_details"]["evidence"]["related_log_evidence_count"] == 1
    assert r_log.json()["verification_details"]["evidence"]["related_source_file_count"] == 0

    # Valid source evidence only -> VERIFIED
    inc2, inv2_id, test2, exec2 = _seed_chain(
        client, db_session, test_project, execution_status=TestExecutionStatus.PASSED, exit_code=0
    )
    inv2 = db_session.execute(
        select(Investigation).where(Investigation.id == uuid.UUID(inv2_id))
    ).scalar_one()
    inv2.evidence = []
    db_session.commit()

    r_src = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{inc2}"
        f"/regression-tests/{test2}/executions/{exec2}/verify"
    )
    assert r_src.status_code == 201
    assert r_src.json()["status"] == "VERIFIED"
    assert r_src.json()["verification_details"]["evidence"]["related_log_evidence_count"] == 0
    assert r_src.json()["verification_details"]["evidence"]["related_source_file_count"] == 1


@pytest.mark.parametrize("bad_exit_code", [1, None])
def test_passed_with_inconsistent_exit_code_returns_inconclusive(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    bad_exit_code: int | None,
) -> None:
    inc_id, _, test_id, exec_id = _seed_chain(
        client,
        db_session,
        test_project,
        execution_status=TestExecutionStatus.PASSED,
        exit_code=bad_exit_code,
    )
    resp = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{inc_id}"
        f"/regression-tests/{test_id}/executions/{exec_id}/verify"
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "INCONCLUSIVE"
    assert "exit code" in body["summary"].lower()


@pytest.mark.parametrize(
    ("raw_error", "forbidden"),
    [
        (r"Failed reading C:\Users\alice\secrets\key.pem", r"C:\Users\alice"),
        ("Failed reading /etc/passwd on host", "/etc/passwd"),
        ("Error connecting to /var/run/docker.sock", "docker.sock"),
        ("Docker daemon refused connection for container 0123456789abcdef", "0123456789abcdef"),
        ("Image delogs-runner-python:0.1.0 pull failed", "delogs-runner-python"),
    ],
)
def test_error_message_sanitization_strips_paths_and_docker_details(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    raw_error: str,
    forbidden: str,
) -> None:
    inc_id, _, test_id, exec_id = _seed_chain(
        client,
        db_session,
        test_project,
        execution_status=TestExecutionStatus.ERROR,
        exit_code=125,
        error_message=raw_error,
    )
    resp = client.post(
        f"/api/v1/projects/{test_project.id}/incidents/{inc_id}"
        f"/regression-tests/{test_id}/executions/{exec_id}/verify"
    )
    assert resp.status_code == 201
    assert forbidden not in resp.text


def test_jsonb_verification_details_must_be_object(
    client: TestClient,
    db_session: Session,
    test_project: Project,
) -> None:
    inc_id, inv_id, test_id, exec_id = _seed_chain(client, db_session, test_project)
    bad_record = FixVerification(
        id=uuid.uuid4(),
        project_id=test_project.id,
        incident_id=uuid.UUID(inc_id),
        investigation_id=uuid.UUID(inv_id),
        regression_test_id=uuid.UUID(test_id),
        test_execution_id=uuid.UUID(exec_id),
        status=VerificationStatus.VERIFIED,
        summary="Invalid JSONB array test",
        verification_details=["not", "an", "object"],  # type: ignore[arg-type]
        created_at=datetime.now(timezone.utc),
    )
    db_session.add(bad_record)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_verification_history_immutable_paginated_and_scoped(
    client: TestClient,
    db_session: Session,
    test_project: Project,
    second_project: Project,
) -> None:
    inc_id, _, test_id, exec_id = _seed_chain(client, db_session, test_project)
    verify_url = (
        f"/api/v1/projects/{test_project.id}/incidents/{inc_id}"
        f"/regression-tests/{test_id}/executions/{exec_id}/verify"
    )

    r1 = client.post(verify_url)
    r2 = client.post(verify_url)
    r3 = client.post(verify_url)
    assert r1.status_code == r2.status_code == r3.status_code == 201

    ids = [r1.json()["id"], r2.json()["id"], r3.json()["id"]]
    assert len(set(ids)) == 3

    # Persisted count in PostgreSQL — none overwritten.
    db_count = db_session.execute(
        select(func.count(FixVerification.id)).where(
            FixVerification.incident_id == uuid.UUID(inc_id)
        )
    ).scalar_one()
    assert db_count == 3

    # Paginated list newest first.
    page = client.get(
        f"/api/v1/projects/{test_project.id}/incidents/{inc_id}/verifications",
        params={"limit": 2, "offset": 0},
    )
    assert page.status_code == 200
    body = page.json()
    assert body["total"] == 3
    assert [item["id"] for item in body["items"]] == [ids[2], ids[1]]

    # Detail endpoint returns exact unchanged record.
    detail = client.get(
        f"/api/v1/projects/{test_project.id}/incidents/{inc_id}/verifications/{ids[0]}"
    )
    assert detail.status_code == 200
    assert detail.json()["id"] == ids[0]
    assert detail.json()["summary"] == r1.json()["summary"]
    assert detail.json()["created_at"] == r1.json()["created_at"]

    # Second page returns the oldest record.
    page2 = client.get(
        f"/api/v1/projects/{test_project.id}/incidents/{inc_id}/verifications",
        params={"limit": 2, "offset": 2},
    )
    assert page2.status_code == 200
    assert [item["id"] for item in page2.json()["items"]] == [ids[0]]

    # Mutation/deletion endpoints are not exposed (HTTP 405).
    verif_url = (
        f"/api/v1/projects/{test_project.id}/incidents/{inc_id}/verifications/{ids[0]}"
    )
    assert client.patch(verif_url, json={"status": "NOT_VERIFIED"}).status_code == 405
    assert client.delete(verif_url).status_code == 405

    # Wrong incident on detail GET -> 404.
    other_inc_id, _, _, _ = _seed_chain(client, db_session, second_project)
    assert (
        client.get(
            f"/api/v1/projects/{test_project.id}/incidents/{other_inc_id}/verifications/{ids[0]}"
        ).status_code
        == 404
    )

    # Cross-project access blocked -> 404.
    assert (
        client.get(
            f"/api/v1/projects/{second_project.id}/incidents/{inc_id}/verifications/{ids[0]}"
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/projects/{test_project.id}/incidents/{inc_id}/verifications/{uuid.uuid4()}"
        ).status_code
        == 404
    )
