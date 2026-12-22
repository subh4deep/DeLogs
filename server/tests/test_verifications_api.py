"""Automated tests for the deterministic Fix Verification Engine against PostgreSQL."""

import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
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

    # Detail endpoint returns exact record.
    detail = client.get(
        f"/api/v1/projects/{test_project.id}/incidents/{inc_id}/verifications/{ids[0]}"
    )
    assert detail.status_code == 200
    assert detail.json()["id"] == ids[0]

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
