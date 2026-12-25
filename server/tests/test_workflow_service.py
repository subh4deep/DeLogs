"""PostgreSQL-backed tests for read-only IncidentWorkflowService.get_workflow_status."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session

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
from app.models.github_repository import GitHubRepository
from app.models.incident import Incident
from app.models.investigation import Investigation
from app.models.log_event import LogEvent
from app.models.project import Project
from app.models.regression_test import RegressionTest
from app.models.test_execution import TestExecution
from app.schemas.workflow import WorkflowStage
from app.services.incident_service import IncidentNotFoundError
from app.services.log_service import ProjectNotFoundError
from app.services.workflow_service import IncidentWorkflowService

_BASE = datetime(2026, 12, 23, 10, 0, 0, tzinfo=timezone.utc)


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
        title="Pool exhausted",
        description="DB pool exhaustion",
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


def _add_log(db: Session, project: Project, inc: Incident, offset_s: int = 0) -> LogEvent:
    ts = _BASE + timedelta(seconds=offset_s)
    log = LogEvent(
        id=uuid.uuid4(),
        project_id=project.id,
        incident_id=inc.id,
        level=LogLevel.ERROR,
        message="pool exhausted",
        source="billing",
        timestamp=ts,
        event_metadata={},
        created_at=ts,
    )
    db.add(log)
    db.commit()
    return log


def _add_investigation(
    db: Session,
    inc: Incident,
    *,
    created_at: datetime,
    with_source: bool = True,
) -> Investigation:
    inv = Investigation(
        id=uuid.uuid4(),
        incident_id=inc.id,
        summary="Summary",
        root_cause="Root cause",
        suggested_fix="Fix",
        confidence_score=0.8,
        evidence=[],
        source_evidence=(
            [
                {
                    "file_path": "app/billing.py",
                    "start_line": 1,
                    "end_line": 10,
                    "explanation": "Matches trace",
                    "relevant_excerpt": "def charge(): pass",
                }
            ]
            if with_source
            else []
        ),
        alternative_causes=[],
        limitations=[],
        created_at=created_at,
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
    created_at: datetime,
    updated_at: datetime | None = None,
) -> RegressionTest:
    rt = RegressionTest(
        id=uuid.uuid4(),
        project_id=project.id,
        incident_id=inc.id,
        investigation_id=inv.id,
        title=f"Test {uuid.uuid4().hex[:8]}",
        description="desc",
        language="python",
        framework="pytest",
        test_code="def test_x():\n    assert charge() == 'ok'\n",
        target_file="app/billing.py",
        target_function="charge",
        test_type=RegressionTestType.REGRESSION,
        expected_behavior="returns ok",
        rationale="guards bug",
        related_log_evidence_ids=[],
        related_source_file_paths=["app/billing.py"],
        status=status,
        created_at=created_at,
        updated_at=updated_at or created_at,
    )
    db.add(rt)
    db.commit()
    return rt


def _add_execution(
    db: Session,
    project: Project,
    rt: RegressionTest,
    *,
    status: TestExecutionStatus,
    created_at: datetime,
) -> TestExecution:
    ex = TestExecution(
        id=uuid.uuid4(),
        regression_test_id=rt.id,
        project_id=project.id,
        status=status,
        exit_code=0 if status == TestExecutionStatus.PASSED else 1,
        stdout="",
        stderr="",
        duration_ms=50,
        started_at=created_at,
        completed_at=created_at,
        created_at=created_at,
    )
    db.add(ex)
    db.commit()
    return ex


def _add_verification(
    db: Session,
    project: Project,
    inc: Incident,
    inv: Investigation,
    rt: RegressionTest,
    ex: TestExecution,
    *,
    status: VerificationStatus,
    created_at: datetime,
) -> FixVerification:
    fv = FixVerification(
        id=uuid.uuid4(),
        project_id=project.id,
        incident_id=inc.id,
        investigation_id=inv.id,
        regression_test_id=rt.id,
        test_execution_id=ex.id,
        status=status,
        summary=f"Status {status.value}",
        verification_details={
            "scope_statement": "Isolated sandbox verification only; production not verified.",
            "production_verified": False,
            "execution_status": ex.status.value,
            "evidence": {
                "execution_status": ex.status.value,
                "exit_code": ex.exit_code,
                "duration_ms": ex.duration_ms,
                "stdout_excerpt": "",
                "stderr_excerpt": "",
                "error_message": None,
                "language": rt.language,
                "framework": rt.framework,
                "target_file": rt.target_file,
                "target_function": rt.target_function,
                "related_log_evidence_count": 0,
                "related_source_file_count": 1,
                "investigation_confidence_score": inv.confidence_score,
            },
            "limitations": ["Production behavior has not been independently verified."],
        },
        created_at=created_at,
    )
    db.add(fv)
    db.commit()
    return fv


def test_missing_and_cross_project_incident_raise_not_found(
    db_session: Session,
    test_project: Project,
    second_project: Project,
) -> None:
    svc = IncidentWorkflowService()
    inc = _create_incident(db_session, test_project)

    with pytest.raises(ProjectNotFoundError):
        svc.get_workflow_status(db_session, uuid.uuid4(), inc.id)

    with pytest.raises(IncidentNotFoundError):
        svc.get_workflow_status(db_session, test_project.id, uuid.uuid4())

    with pytest.raises(IncidentNotFoundError):
        svc.get_workflow_status(db_session, second_project.id, inc.id)


def test_detected_stage_and_github_metadata_without_secrets(
    db_session: Session,
    test_project: Project,
) -> None:
    repo = GitHubRepository(
        id=uuid.uuid4(),
        project_id=test_project.id,
        owner="acme",
        name="billing",
        full_name="acme/billing",
        default_branch="main",
        is_private=True,
        root_path="server",
        repo_url="https://github.com/acme/billing",
        last_commit_sha="a" * 40,
        last_synced_at=_BASE,
        created_at=_BASE,
        updated_at=_BASE,
    )
    db_session.add(repo)
    inc = _create_incident(db_session, test_project)
    _add_log(db_session, test_project, inc, 0)
    _add_log(db_session, test_project, inc, 5)

    snap = IncidentWorkflowService().get_workflow_status(db_session, test_project.id, inc.id)
    assert snap.workflow_stage == WorkflowStage.DETECTED
    assert snap.incident_status == IncidentStatus.OPEN
    assert snap.linked_log_count == 2
    assert snap.investigation_count == 0
    assert snap.github_repository is not None
    assert snap.github_repository.full_name == "acme/billing"
    assert "token" not in snap.github_repository.model_dump()
    assert "investigate" in snap.allowed_next_actions
    assert "execute_approved_test" not in snap.allowed_next_actions
    assert "generate_tests" not in snap.allowed_next_actions
    assert "human_resolve_incident" in snap.allowed_next_actions


def test_investigated_generated_rejected_and_approved_stages(
    db_session: Session,
    test_project: Project,
) -> None:
    svc = IncidentWorkflowService()
    inc = _create_incident(db_session, test_project)
    inv = _add_investigation(db_session, inc, created_at=_BASE + timedelta(minutes=1))

    # Investigation only -> INVESTIGATED
    snap1 = svc.get_workflow_status(db_session, test_project.id, inc.id)
    assert snap1.workflow_stage == WorkflowStage.INVESTIGATED
    assert "generate_tests" in snap1.allowed_next_actions
    assert "execute_approved_test" not in snap1.allowed_next_actions

    # Only REJECTED test -> still INVESTIGATED (never AWAITING_TEST_APPROVAL)
    _add_test(
        db_session,
        test_project,
        inc,
        inv,
        status=RegressionTestStatus.REJECTED,
        created_at=_BASE + timedelta(minutes=2),
    )
    snap2 = svc.get_workflow_status(db_session, test_project.id, inc.id)
    assert snap2.workflow_stage == WorkflowStage.INVESTIGATED
    assert snap2.regression_test_counts.rejected == 1
    assert "approve_or_reject_tests" not in snap2.allowed_next_actions
    assert "execute_approved_test" not in snap2.allowed_next_actions

    # GENERATED test -> AWAITING_TEST_APPROVAL
    _add_test(
        db_session,
        test_project,
        inc,
        inv,
        status=RegressionTestStatus.GENERATED,
        created_at=_BASE + timedelta(minutes=3),
    )
    snap3 = svc.get_workflow_status(db_session, test_project.id, inc.id)
    assert snap3.workflow_stage == WorkflowStage.AWAITING_TEST_APPROVAL
    assert snap3.regression_test_counts.generated == 1
    assert "approve_or_reject_tests" in snap3.allowed_next_actions
    assert "execute_approved_test" not in snap3.allowed_next_actions

    # APPROVED test without execution -> READY_FOR_EXECUTION
    _add_test(
        db_session,
        test_project,
        inc,
        inv,
        status=RegressionTestStatus.APPROVED,
        created_at=_BASE + timedelta(minutes=4),
    )
    snap4 = svc.get_workflow_status(db_session, test_project.id, inc.id)
    assert snap4.workflow_stage == WorkflowStage.READY_FOR_EXECUTION
    assert snap4.regression_test_counts.total == 3
    assert snap4.regression_test_counts.approved == 1
    assert "execute_approved_test" in snap4.allowed_next_actions


@pytest.mark.parametrize(
    ("verif_status", "expected_stage"),
    [
        (VerificationStatus.VERIFIED, WorkflowStage.VERIFIED),
        (VerificationStatus.NOT_VERIFIED, WorkflowStage.NOT_VERIFIED),
        (VerificationStatus.INCONCLUSIVE, WorkflowStage.INCONCLUSIVE),
    ],
)
def test_execution_and_verification_outcomes_and_incident_unchanged(
    db_session: Session,
    test_project: Project,
    verif_status: VerificationStatus,
    expected_stage: WorkflowStage,
) -> None:
    svc = IncidentWorkflowService()
    inc = _create_incident(db_session, test_project, status=IncidentStatus.OPEN)
    inv = _add_investigation(db_session, inc, created_at=_BASE + timedelta(minutes=1))
    rt = _add_test(
        db_session,
        test_project,
        inc,
        inv,
        status=RegressionTestStatus.APPROVED,
        created_at=_BASE + timedelta(minutes=2),
    )
    ex = _add_execution(
        db_session,
        test_project,
        rt,
        status=TestExecutionStatus.PASSED,
        created_at=_BASE + timedelta(minutes=3),
    )

    # Execution without verification -> EXECUTED
    snap_exec = svc.get_workflow_status(db_session, test_project.id, inc.id)
    assert snap_exec.workflow_stage == WorkflowStage.EXECUTED
    assert snap_exec.execution_count == 1
    assert snap_exec.latest_execution is not None and snap_exec.latest_execution.id == ex.id
    assert "verify_execution" in snap_exec.allowed_next_actions

    fv = _add_verification(
        db_session,
        test_project,
        inc,
        inv,
        rt,
        ex,
        status=verif_status,
        created_at=_BASE + timedelta(minutes=4),
    )
    snap_verif = svc.get_workflow_status(db_session, test_project.id, inc.id)
    assert snap_verif.workflow_stage == expected_stage
    assert snap_verif.verification_count == 1
    assert snap_verif.latest_verification is not None and snap_verif.latest_verification.id == fv.id
    assert "review_verification" in snap_verif.allowed_next_actions
    assert snap_verif.incident_status == IncidentStatus.OPEN


def test_stale_verification_does_not_hide_newer_execution_test_or_investigation(
    db_session: Session,
    test_project: Project,
) -> None:
    svc = IncidentWorkflowService()
    inc = _create_incident(db_session, test_project)
    inv1 = _add_investigation(db_session, inc, created_at=_BASE + timedelta(minutes=1))
    rt1 = _add_test(
        db_session,
        test_project,
        inc,
        inv1,
        status=RegressionTestStatus.APPROVED,
        created_at=_BASE + timedelta(minutes=2),
    )
    ex1 = _add_execution(
        db_session,
        test_project,
        rt1,
        status=TestExecutionStatus.PASSED,
        created_at=_BASE + timedelta(minutes=3),
    )
    _add_verification(
        db_session,
        test_project,
        inc,
        inv1,
        rt1,
        ex1,
        status=VerificationStatus.VERIFIED,
        created_at=_BASE + timedelta(minutes=4),
    )
    assert svc.get_workflow_status(db_session, test_project.id, inc.id).workflow_stage == WorkflowStage.VERIFIED

    # Newer execution supersedes stale verification -> EXECUTED
    ex2 = _add_execution(
        db_session,
        test_project,
        rt1,
        status=TestExecutionStatus.FAILED,
        created_at=_BASE + timedelta(minutes=5),
    )
    snap_ex2 = svc.get_workflow_status(db_session, test_project.id, inc.id)
    assert snap_ex2.workflow_stage == WorkflowStage.EXECUTED
    assert snap_ex2.latest_execution is not None and snap_ex2.latest_execution.id == ex2.id

    # Newer GENERATED test supersedes stale execution -> AWAITING_TEST_APPROVAL
    _add_test(
        db_session,
        test_project,
        inc,
        inv1,
        status=RegressionTestStatus.GENERATED,
        created_at=_BASE + timedelta(minutes=6),
    )
    snap_gen = svc.get_workflow_status(db_session, test_project.id, inc.id)
    assert snap_gen.workflow_stage == WorkflowStage.AWAITING_TEST_APPROVAL

    # Newer investigation created while a GENERATED test is still pending keeps
    # AWAITING_TEST_APPROVAL active and updates latest_investigation/count.
    inv2 = _add_investigation(db_session, inc, created_at=_BASE + timedelta(minutes=7))
    assert snap_gen.latest_investigation is not None
    snap_inv2 = svc.get_workflow_status(db_session, test_project.id, inc.id)
    assert snap_inv2.latest_investigation is not None and snap_inv2.latest_investigation.id == inv2.id
    assert snap_inv2.investigation_count == 2
    assert snap_inv2.workflow_stage == WorkflowStage.AWAITING_TEST_APPROVAL


def test_newer_investigation_and_newly_approved_test_supersede_stale_verification(
    db_session: Session,
    test_project: Project,
) -> None:
    svc = IncidentWorkflowService()
    inc = _create_incident(db_session, test_project)
    inv1 = _add_investigation(db_session, inc, created_at=_BASE + timedelta(minutes=1))
    rt1 = _add_test(
        db_session,
        test_project,
        inc,
        inv1,
        status=RegressionTestStatus.APPROVED,
        created_at=_BASE + timedelta(minutes=2),
    )
    ex1 = _add_execution(
        db_session,
        test_project,
        rt1,
        status=TestExecutionStatus.PASSED,
        created_at=_BASE + timedelta(minutes=3),
    )
    _add_verification(
        db_session,
        test_project,
        inc,
        inv1,
        rt1,
        ex1,
        status=VerificationStatus.VERIFIED,
        created_at=_BASE + timedelta(minutes=4),
    )

    # Newer investigation with no pending/unexecuted tests -> INVESTIGATED
    inv2 = _add_investigation(db_session, inc, created_at=_BASE + timedelta(minutes=5))
    snap_inv2 = svc.get_workflow_status(db_session, test_project.id, inc.id)
    assert snap_inv2.workflow_stage == WorkflowStage.INVESTIGATED
    assert snap_inv2.latest_investigation is not None and snap_inv2.latest_investigation.id == inv2.id
    assert "review_verification" not in snap_inv2.allowed_next_actions

    # Newly APPROVED unexecuted test -> READY_FOR_EXECUTION
    _add_test(
        db_session,
        test_project,
        inc,
        inv2,
        status=RegressionTestStatus.APPROVED,
        created_at=_BASE + timedelta(minutes=6),
        updated_at=_BASE + timedelta(minutes=6),
    )
    snap_approved = svc.get_workflow_status(db_session, test_project.id, inc.id)
    assert snap_approved.workflow_stage == WorkflowStage.READY_FOR_EXECUTION
    assert "execute_approved_test" in snap_approved.allowed_next_actions


def test_latest_selection_uses_id_tie_breaker_on_equal_timestamps(
    db_session: Session,
    test_project: Project,
) -> None:
    svc = IncidentWorkflowService()
    inc = _create_incident(db_session, test_project)
    same_ts = _BASE + timedelta(minutes=1)
    inv_a = _add_investigation(db_session, inc, created_at=same_ts)
    inv_b = _add_investigation(db_session, inc, created_at=same_ts)
    expected_id = max(inv_a.id, inv_b.id)

    snap = svc.get_workflow_status(db_session, test_project.id, inc.id)
    assert snap.investigation_count == 2
    assert snap.latest_investigation is not None
    assert snap.latest_investigation.id == expected_id
    assert snap.workflow_stage == WorkflowStage.INVESTIGATED
    assert snap.incident_status == IncidentStatus.OPEN
