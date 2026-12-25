"""Workflow status aggregation and human-gated orchestration service."""

from collections.abc import Callable
import logging
import uuid

from sqlalchemy import exists, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.enums import (
    IncidentStatus,
    RegressionTestStatus,
)
from app.models.fix_verification import FixVerification
from app.models.github_repository import GitHubRepository
from app.models.incident import Incident
from app.models.investigation import Investigation
from app.models.log_event import LogEvent
from app.models.project import Project
from app.models.regression_test import RegressionTest
from app.models.test_execution import TestExecution
from app.schemas.github import GitHubRepositoryResponse
from app.schemas.incident import IncidentResponse
from app.schemas.investigation import InvestigationResponse
from app.schemas.regression_test import (
    RegressionTestGenerateRequest,
    RegressionTestResponse,
)
from app.schemas.test_execution import TestExecutionResponse
from app.schemas.verification import FixVerificationResponse
from app.schemas.workflow import (
    WorkflowPrepareRequest,
    WorkflowPrepareResponse,
    WorkflowRegressionTestCounts,
    WorkflowStage,
    WorkflowStatusResponse,
    WorkflowStepError,
    WorkflowTestGenerationStatus,
    WorkflowVerifyApprovedRequest,
    WorkflowVerifyApprovedResponse,
)
from app.services.fix_verification_service import FixVerificationService
from app.services.github import GitHubClient
from app.services.incident_service import IncidentNotFoundError
from app.services.investigation_service import create_investigation
from app.services.llm import (
    LLMAuthenticationError,
    LLMNotConfiguredError,
    LLMProvider,
    LLMProviderError,
    LLMRateLimitError,
    LLMResponseFormatError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from app.services.log_service import DatabaseOperationError, ProjectNotFoundError
from app.services.regression_test_context_service import InsufficientSourceContextError
from app.services.regression_test_service import (
    DuplicateRegressionTestError,
    RegressionTestGenerationService,
    RegressionTestNotFoundError,
)
from app.services.regression_test_validator import RegressionTestValidationError
from app.services.sandbox import (
    SandboxRunner,
    SandboxUnavailableError,
    UnsupportedRuntimeError,
)
from app.services.test_execution_service import (
    SandboxUnavailableWithExecutionError,
    TestExecutionService,
    TestNotApprovedError,
    UnsupportedRuntimeWithExecutionError,
)

logger = logging.getLogger(__name__)

_TEST_GENERATION_ERROR_MAP: tuple[tuple[type[Exception], str, str], ...] = (
    (
        InsufficientSourceContextError,
        "INSUFFICIENT_SOURCE_CONTEXT",
        "Regression test generation could not build usable source-code context. "
        "The investigation is persisted; review connected repository files before retrying.",
    ),
    (
        RegressionTestValidationError,
        "VALIDATION_FAILED",
        "Generated regression tests failed validation and were not persisted. "
        "The investigation is persisted.",
    ),
    (
        DuplicateRegressionTestError,
        "DUPLICATE_REGRESSION_TEST",
        "Generated tests conflicted with existing tests for this investigation. "
        "Review existing tests before retrying.",
    ),
    (
        LLMTimeoutError,
        "LLM_TIMEOUT",
        "Regression test generation timed out. The investigation is persisted; "
        "check existing tests before retrying.",
    ),
    (
        LLMRateLimitError,
        "LLM_RATE_LIMITED",
        "LLM provider rate limit reached during regression test generation. "
        "The investigation is persisted; retry later with reuse_latest_investigation=true.",
    ),
    (
        LLMAuthenticationError,
        "LLM_AUTH_ERROR",
        "LLM provider authentication failed during regression test generation. "
        "The investigation is persisted.",
    ),
    (
        LLMNotConfiguredError,
        "LLM_NOT_CONFIGURED",
        "LLM provider is not configured for regression test generation. "
        "The investigation is persisted.",
    ),
    (
        LLMResponseFormatError,
        "LLM_BAD_RESPONSE",
        "LLM provider returned an invalid response during regression test generation. "
        "The investigation is persisted.",
    ),
    (
        LLMUnavailableError,
        "LLM_UNAVAILABLE",
        "LLM provider is unavailable during regression test generation. "
        "The investigation is persisted.",
    ),
    (
        LLMProviderError,
        "LLM_PROVIDER_ERROR",
        "LLM provider encountered an error during regression test generation. "
        "The investigation is persisted.",
    ),
)


def _has_usable_source_evidence(investigation: Investigation) -> bool:
    """Return True if investigation.source_evidence contains a non-empty file_path."""
    raw = investigation.source_evidence
    if not isinstance(raw, list) or not raw:
        return False
    for item in raw:
        if isinstance(item, dict):
            file_path = item.get("file_path")
            if isinstance(file_path, str) and file_path.strip():
                return True
    return False


def _is_valid_existing_investigation(investigation: Investigation | None) -> bool:
    """Return True when a persisted investigation has required summary and root_cause."""
    return (
        investigation is not None
        and isinstance(investigation.summary, str)
        and bool(investigation.summary.strip())
        and isinstance(investigation.root_cause, str)
        and bool(investigation.root_cause.strip())
    )


def _map_test_generation_error(exc: Exception) -> WorkflowStepError | None:
    """Convert expected test-generation failures to safe WorkflowStepError objects."""
    for exc_type, code, message in _TEST_GENERATION_ERROR_MAP:
        if isinstance(exc, exc_type):
            return WorkflowStepError(step="test_generation", code=code, message=message)
    return None


def _direct_verify_action(
    project_id: uuid.UUID,
    incident_id: uuid.UUID,
    regression_test_id: uuid.UUID,
    execution_id: uuid.UUID,
) -> str:
    return (
        f"POST /api/v1/projects/{project_id}/incidents/{incident_id}"
        f"/regression-tests/{regression_test_id}/executions/{execution_id}/verify"
    )


def _is_verification_stale(
    latest_verification: FixVerification,
    *,
    latest_investigation: Investigation | None,
    latest_generated_test: RegressionTest | None,
    latest_approved_test: RegressionTest | None,
    latest_execution: TestExecution | None,
) -> bool:
    """Return True if a newer workflow record supersedes latest_verification.

    Compares (created_at, id) tuples with linked-ID checks so equal timestamps
    resolve deterministically and stale verifications never hide newer attempts.
    """
    verif_key = (latest_verification.created_at, latest_verification.id)

    if (
        latest_investigation is not None
        and latest_investigation.id != latest_verification.investigation_id
        and (latest_investigation.created_at, latest_investigation.id) > verif_key
    ):
        return True

    if (
        latest_execution is not None
        and latest_execution.id != latest_verification.test_execution_id
        and (latest_execution.created_at, latest_execution.id) > verif_key
    ):
        return True

    if (
        latest_generated_test is not None
        and (latest_generated_test.created_at, latest_generated_test.id) > verif_key
    ):
        return True

    if (
        latest_approved_test is not None
        and latest_approved_test.id != latest_verification.regression_test_id
        and (latest_approved_test.updated_at, latest_approved_test.id) > verif_key
    ):
        return True

    return False


def _is_execution_superseded(
    latest_execution: TestExecution,
    *,
    latest_investigation: Investigation | None,
    latest_generated_test: RegressionTest | None,
    has_unexecuted_approved_test: bool,
    latest_approved_unexecuted: RegressionTest | None,
) -> bool:
    """Return True if a newer investigation or test supersedes latest_execution."""
    exec_key = (latest_execution.created_at, latest_execution.id)

    if (
        latest_investigation is not None
        and (latest_investigation.created_at, latest_investigation.id) > exec_key
    ):
        return True

    if (
        latest_generated_test is not None
        and (latest_generated_test.created_at, latest_generated_test.id) > exec_key
    ):
        return True

    if (
        has_unexecuted_approved_test
        and latest_approved_unexecuted is not None
        and (latest_approved_unexecuted.updated_at, latest_approved_unexecuted.id) > exec_key
    ):
        return True

    return False


def _derive_workflow_stage(
    *,
    latest_investigation: Investigation | None,
    test_counts: WorkflowRegressionTestCounts,
    latest_generated_test: RegressionTest | None,
    latest_approved_test: RegressionTest | None,
    latest_approved_unexecuted: RegressionTest | None,
    latest_execution: TestExecution | None,
    latest_verification: FixVerification | None,
) -> WorkflowStage:
    """Derive current workflow stage strictly from persisted records (never incident.status).

    Precedence:
    1. Latest verification (VERIFIED / NOT_VERIFIED / INCONCLUSIVE) when not superseded.
    2. Latest execution without a subsequent verification (EXECUTED) when not superseded.
    3. Approved test without any execution (READY_FOR_EXECUTION).
    4. Generated test awaiting human review (AWAITING_TEST_APPROVAL).
    5. Existing investigation (INVESTIGATED) — rejected tests alone remain here.
    6. Otherwise DETECTED.
    """
    has_unexecuted_approved_test = latest_approved_unexecuted is not None

    if latest_verification is not None and not _is_verification_stale(
        latest_verification,
        latest_investigation=latest_investigation,
        latest_generated_test=latest_generated_test,
        latest_approved_test=latest_approved_test,
        latest_execution=latest_execution,
    ):
        return WorkflowStage(latest_verification.status.value)

    if (
        latest_execution is not None
        and (
            latest_verification is None
            or latest_verification.test_execution_id != latest_execution.id
        )
        and not _is_execution_superseded(
            latest_execution,
            latest_investigation=latest_investigation,
            latest_generated_test=latest_generated_test,
            has_unexecuted_approved_test=has_unexecuted_approved_test,
            latest_approved_unexecuted=latest_approved_unexecuted,
        )
    ):
        return WorkflowStage.EXECUTED

    if test_counts.approved > 0 and has_unexecuted_approved_test:
        return WorkflowStage.READY_FOR_EXECUTION

    if test_counts.generated > 0:
        return WorkflowStage.AWAITING_TEST_APPROVAL

    if latest_investigation is not None:
        return WorkflowStage.INVESTIGATED

    return WorkflowStage.DETECTED


def _derive_allowed_next_actions(
    *,
    incident_status: IncidentStatus,
    workflow_stage: WorkflowStage,
    latest_investigation: Investigation | None,
    test_counts: WorkflowRegressionTestCounts,
    latest_execution: TestExecution | None,
    latest_verification: FixVerification | None,
) -> list[str]:
    """Derive allowed actions honoring all human approval gates."""
    actions: list[str] = ["investigate"]

    if latest_investigation is not None and _has_usable_source_evidence(
        latest_investigation
    ):
        actions.append("generate_tests")

    if test_counts.generated > 0:
        actions.append("approve_or_reject_tests")

    if test_counts.approved > 0:
        actions.append("execute_approved_test")

    if latest_execution is not None and (
        latest_verification is None
        or latest_verification.test_execution_id != latest_execution.id
    ):
        actions.append("verify_execution")

    if workflow_stage in (
        WorkflowStage.VERIFIED,
        WorkflowStage.NOT_VERIFIED,
        WorkflowStage.INCONCLUSIVE,
    ):
        actions.append("review_verification")

    if incident_status != IncidentStatus.RESOLVED:
        actions.append("human_resolve_incident")

    return actions


class IncidentWorkflowService:
    """Workflow status aggregation and human-gated orchestration service."""

    def __init__(
        self,
        *,
        investigation_fn: Callable[..., Investigation] | None = None,
        regression_test_service: RegressionTestGenerationService | None = None,
        test_execution_service: TestExecutionService | None = None,
        fix_verification_service: FixVerificationService | None = None,
    ) -> None:
        self._investigation_fn = investigation_fn or create_investigation
        self._regression_test_service = regression_test_service
        self._test_execution_service = test_execution_service
        self._fix_verification_service = fix_verification_service

    def _ensure_project_incident(
        self,
        db: Session,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
    ) -> Incident:
        project_exists = db.execute(
            select(Project.id).where(Project.id == project_id)
        ).scalar_one_or_none()
        if project_exists is None:
            raise ProjectNotFoundError(f"Project '{project_id}' was not found.")

        incident = db.execute(
            select(Incident).where(
                Incident.id == incident_id,
                Incident.project_id == project_id,
            )
        ).scalar_one_or_none()
        if incident is None:
            raise IncidentNotFoundError(
                f"Incident '{incident_id}' was not found in project '{project_id}'."
            )
        return incident

    def prepare_incident_workflow(
        self,
        db: Session,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
        payload: WorkflowPrepareRequest,
        *,
        investigation_provider: LLMProvider | None = None,
        test_generation_provider: LLMProvider | None = None,
        github_client: GitHubClient | None = None,
    ) -> WorkflowPrepareResponse:
        """Reuse or create an investigation and optionally generate proposed regression tests.

        Never approves tests, runs sandbox containers, or modifies incident.status.
        Expected test-generation failures after an investigation is available return a
        partial WorkflowPrepareResponse with test_generation_status=FAILED and a
        sanitized WorkflowStepError. Database failures and unexpected errors propagate.
        """
        try:
            incident = self._ensure_project_incident(db, project_id, incident_id)
            if payload.generate_tests:
                max_allowed = get_settings().regression_test_max_cases
                if payload.max_test_cases > max_allowed:
                    raise RegressionTestValidationError(
                        f"max_test_cases ({payload.max_test_cases}) exceeds configured limit "
                        f"of {max_allowed}."
                    )
            has_github_repo = (
                db.execute(
                    select(GitHubRepository.id).where(
                        GitHubRepository.project_id == project_id
                    )
                ).scalar_one_or_none()
                is not None
            )
            latest_investigation = None
            if payload.reuse_latest_investigation:
                latest_investigation = db.execute(
                    select(Investigation)
                    .where(Investigation.incident_id == incident_id)
                    .order_by(Investigation.created_at.desc(), Investigation.id.desc())
                    .limit(1)
                ).scalar_one_or_none()
        except (
            ProjectNotFoundError,
            IncidentNotFoundError,
            RegressionTestValidationError,
        ):
            raise
        except SQLAlchemyError as exc:
            logger.warning("Failed loading workflow prepare context (%s).", type(exc).__name__)
            raise DatabaseOperationError("Failed to load incident workflow context.") from exc

        if payload.reuse_latest_investigation and _is_valid_existing_investigation(
            latest_investigation
        ):
            assert latest_investigation is not None
            investigation = latest_investigation
            investigation_reused = True
        else:
            investigation = self._investigation_fn(
                db,
                project_id,
                incident_id,
                provider=investigation_provider,
                github_client=github_client,
            )
            investigation_reused = False

        incident_status = incident.status
        investigation_id = investigation.id
        investigation_response = InvestigationResponse.model_validate(investigation)
        has_source = _has_usable_source_evidence(investigation)
        human_resolve = (
            ["human_resolve_incident"]
            if incident_status != IncidentStatus.RESOLVED
            else []
        )

        missing_source_actions = (
            ["investigate", *human_resolve]
            if has_github_repo
            else ["connect_github_repository", "investigate", *human_resolve]
        )

        if not payload.generate_tests:
            next_actions = (
                ["generate_tests", *human_resolve]
                if has_source
                else missing_source_actions
            )
            return WorkflowPrepareResponse(
                stage_reached=WorkflowStage.INVESTIGATED,
                investigation=investigation_response,
                investigation_reused=investigation_reused,
                test_generation_status=WorkflowTestGenerationStatus.NOT_REQUESTED,
                generated_tests=[],
                step_errors=[],
                next_actions=next_actions,
            )

        if not has_source:
            return WorkflowPrepareResponse(
                stage_reached=WorkflowStage.INVESTIGATED,
                investigation=investigation_response,
                investigation_reused=investigation_reused,
                test_generation_status=WorkflowTestGenerationStatus.SKIPPED_NO_SOURCE_CONTEXT,
                generated_tests=[],
                step_errors=[],
                next_actions=missing_source_actions,
            )

        assert payload.language is not None and payload.framework is not None
        gen_request = RegressionTestGenerateRequest(
            investigation_id=investigation_id,
            language=payload.language,
            framework=payload.framework,
            max_test_cases=payload.max_test_cases,
        )
        test_service = self._regression_test_service or RegressionTestGenerationService()
        try:
            generated_records = test_service.generate_regression_tests(
                db,
                project_id,
                incident_id,
                gen_request,
                provider=test_generation_provider,
            )
        except (ProjectNotFoundError, IncidentNotFoundError, DatabaseOperationError):
            raise
        except Exception as exc:
            step_error = _map_test_generation_error(exc)
            if step_error is None:
                raise
            logger.warning(
                "Prepare workflow test generation failed (%s).",
                step_error.code,
            )
            if step_error.code == "DUPLICATE_REGRESSION_TEST":
                failure_actions = ["review_existing_tests", *human_resolve]
            else:
                failure_actions = ["review_existing_tests", "generate_tests", *human_resolve]
            return WorkflowPrepareResponse(
                stage_reached=WorkflowStage.INVESTIGATED,
                investigation=investigation_response,
                investigation_reused=investigation_reused,
                test_generation_status=WorkflowTestGenerationStatus.FAILED,
                generated_tests=[],
                step_errors=[step_error],
                next_actions=failure_actions,
            )

        return WorkflowPrepareResponse(
            stage_reached=WorkflowStage.AWAITING_TEST_APPROVAL,
            investigation=investigation_response,
            investigation_reused=investigation_reused,
            test_generation_status=WorkflowTestGenerationStatus.GENERATED,
            generated_tests=[
                RegressionTestResponse.model_validate(record)
                for record in generated_records
            ],
            step_errors=[],
            next_actions=["approve_or_reject_tests", *human_resolve],
        )

    def run_approved_test_workflow(
        self,
        db: Session,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
        payload: WorkflowVerifyApprovedRequest,
        *,
        runner: SandboxRunner | None = None,
    ) -> WorkflowVerifyApprovedResponse:
        """Execute an APPROVED regression test and run deterministic verification.

        Never invokes the sandbox for GENERATED or REJECTED tests, never retries
        Docker automatically, never reruns execution if verification fails, and
        never modifies incident.status.
        """
        test_id = payload.regression_test_id
        try:
            incident = self._ensure_project_incident(db, project_id, incident_id)
            test_record = db.execute(
                select(RegressionTest).where(
                    RegressionTest.id == test_id,
                    RegressionTest.project_id == project_id,
                    RegressionTest.incident_id == incident_id,
                )
            ).scalar_one_or_none()
            if test_record is None:
                raise RegressionTestNotFoundError(
                    f"Regression test '{test_id}' was not found for incident '{incident_id}'."
                )
            if test_record.status != RegressionTestStatus.APPROVED:
                raise TestNotApprovedError(
                    f"Only APPROVED regression tests can be executed (current status: "
                    f"'{test_record.status.value}')."
                )
        except (
            ProjectNotFoundError,
            IncidentNotFoundError,
            RegressionTestNotFoundError,
            TestNotApprovedError,
        ):
            raise
        except SQLAlchemyError as exc:
            logger.warning("Failed loading test for verify workflow (%s).", type(exc).__name__)
            raise DatabaseOperationError("Failed to load regression test.") from exc

        human_resolve = (
            ["human_resolve_incident"]
            if incident.status != IncidentStatus.RESOLVED
            else []
        )
        exec_service = self._test_execution_service or TestExecutionService()
        verif_service = self._fix_verification_service or FixVerificationService()
        step_errors: list[WorkflowStepError] = []

        try:
            execution = exec_service.execute_approved_test(
                db,
                project_id,
                incident_id,
                test_id,
                runner=runner,
            )
        except (SandboxUnavailableError, UnsupportedRuntimeError) as exc:
            if not isinstance(
                exc,
                (SandboxUnavailableWithExecutionError, UnsupportedRuntimeWithExecutionError),
            ):
                raise
            persisted_execution = self._load_execution_by_id(
                db,
                project_id=project_id,
                test_id=test_id,
                execution_id=exc.execution_id,
            )
            if persisted_execution is None:
                raise
            execution = persisted_execution
            if isinstance(exc, SandboxUnavailableError):
                step_errors.append(
                    WorkflowStepError(
                        step="execution",
                        code="SANDBOX_UNAVAILABLE",
                        message=(
                            "Docker sandbox runner is unavailable. The ERROR execution record "
                            "was persisted; no host fallback or automatic retry was attempted."
                        ),
                    )
                )
            else:
                step_errors.append(
                    WorkflowStepError(
                        step="execution",
                        code="UNSUPPORTED_RUNTIME",
                        message=(
                            "Requested runtime is unsupported by the sandbox runner. "
                            "The ERROR execution record was persisted."
                        ),
                    )
                )

        execution_id = execution.id
        execution_response = TestExecutionResponse.model_validate(execution)

        verification: FixVerification | None = None
        try:
            verification = verif_service.verify_execution(
                db,
                project_id,
                incident_id,
                test_id,
                execution_id,
            )
        except DatabaseOperationError:
            logger.warning(
                "Verification persistence failed after execution '%s'.",
                execution_id,
            )
            step_errors.append(
                WorkflowStepError(
                    step="verification",
                    code="VERIFICATION_FAILED",
                    message=(
                        "Execution was persisted, but creating the verification report failed. "
                        "Use the direct verification endpoint to retry without rerunning the test."
                    ),
                )
            )

        if verification is not None:
            stage_reached = WorkflowStage(verification.status.value)
            next_actions = ["review_verification"]
            if any(err.step == "execution" for err in step_errors):
                next_actions.append("check_sandbox_availability")
            next_actions.extend(human_resolve)
        else:
            stage_reached = WorkflowStage.EXECUTED
            next_actions = [
                _direct_verify_action(project_id, incident_id, test_id, execution_id)
            ]
            if any(err.step == "execution" for err in step_errors):
                next_actions.append("check_sandbox_availability")
            next_actions.extend(human_resolve)

        return WorkflowVerifyApprovedResponse(
            stage_reached=stage_reached,
            execution=execution_response,
            verification=(
                FixVerificationResponse.model_validate(verification)
                if verification is not None
                else None
            ),
            step_errors=step_errors,
            next_actions=next_actions,
        )

    def _load_execution_by_id(
        self,
        db: Session,
        *,
        project_id: uuid.UUID,
        test_id: uuid.UUID,
        execution_id: uuid.UUID,
    ) -> TestExecution | None:
        try:
            return db.execute(
                select(TestExecution).where(
                    TestExecution.id == execution_id,
                    TestExecution.project_id == project_id,
                    TestExecution.regression_test_id == test_id,
                )
            ).scalar_one_or_none()
        except SQLAlchemyError as exc:
            logger.warning(
                "Failed loading persisted error execution (%s).",
                type(exc).__name__,
            )
            return None

    def get_workflow_status(
        self,
        db: Session,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
    ) -> WorkflowStatusResponse:
        """Aggregate persisted workflow artifacts for an incident using bounded queries."""
        try:
            project_exists = db.execute(
                select(Project.id).where(Project.id == project_id)
            ).scalar_one_or_none()
            if project_exists is None:
                raise ProjectNotFoundError(f"Project '{project_id}' was not found.")

            incident = db.execute(
                select(Incident).where(
                    Incident.id == incident_id,
                    Incident.project_id == project_id,
                )
            ).scalar_one_or_none()
            if incident is None:
                raise IncidentNotFoundError(
                    f"Incident '{incident_id}' was not found in project '{project_id}'."
                )

            github_repo = db.execute(
                select(GitHubRepository).where(GitHubRepository.project_id == project_id)
            ).scalar_one_or_none()

            linked_log_count = int(
                db.execute(
                    select(func.count(LogEvent.id)).where(
                        LogEvent.project_id == project_id,
                        LogEvent.incident_id == incident_id,
                    )
                ).scalar_one()
            )

            investigation_count = int(
                db.execute(
                    select(func.count(Investigation.id)).where(
                        Investigation.incident_id == incident_id
                    )
                ).scalar_one()
            )
            latest_investigation = db.execute(
                select(Investigation)
                .where(Investigation.incident_id == incident_id)
                .order_by(Investigation.created_at.desc(), Investigation.id.desc())
                .limit(1)
            ).scalar_one_or_none()

            grouped_test_rows = db.execute(
                select(RegressionTest.status, func.count(RegressionTest.id))
                .where(
                    RegressionTest.project_id == project_id,
                    RegressionTest.incident_id == incident_id,
                )
                .group_by(RegressionTest.status)
            ).all()
            status_counts = {status_val: int(cnt) for status_val, cnt in grouped_test_rows}
            test_counts = WorkflowRegressionTestCounts(
                total=sum(status_counts.values()),
                generated=status_counts.get(RegressionTestStatus.GENERATED, 0),
                approved=status_counts.get(RegressionTestStatus.APPROVED, 0),
                rejected=status_counts.get(RegressionTestStatus.REJECTED, 0),
            )

            latest_generated_test = None
            if test_counts.generated > 0:
                latest_generated_test = db.execute(
                    select(RegressionTest)
                    .where(
                        RegressionTest.project_id == project_id,
                        RegressionTest.incident_id == incident_id,
                        RegressionTest.status == RegressionTestStatus.GENERATED,
                    )
                    .order_by(RegressionTest.created_at.desc(), RegressionTest.id.desc())
                    .limit(1)
                ).scalar_one_or_none()

            latest_approved_test = None
            latest_approved_unexecuted = None
            if test_counts.approved > 0:
                latest_approved_test = db.execute(
                    select(RegressionTest)
                    .where(
                        RegressionTest.project_id == project_id,
                        RegressionTest.incident_id == incident_id,
                        RegressionTest.status == RegressionTestStatus.APPROVED,
                    )
                    .order_by(RegressionTest.updated_at.desc(), RegressionTest.id.desc())
                    .limit(1)
                ).scalar_one_or_none()

                latest_approved_unexecuted = db.execute(
                    select(RegressionTest)
                    .where(
                        RegressionTest.project_id == project_id,
                        RegressionTest.incident_id == incident_id,
                        RegressionTest.status == RegressionTestStatus.APPROVED,
                        ~exists(
                            select(TestExecution.id).where(
                                TestExecution.regression_test_id == RegressionTest.id,
                                TestExecution.project_id == project_id,
                            )
                        ),
                    )
                    .order_by(RegressionTest.updated_at.desc(), RegressionTest.id.desc())
                    .limit(1)
                ).scalar_one_or_none()

            execution_count = int(
                db.execute(
                    select(func.count(TestExecution.id))
                    .join(
                        RegressionTest,
                        TestExecution.regression_test_id == RegressionTest.id,
                    )
                    .where(
                        RegressionTest.project_id == project_id,
                        RegressionTest.incident_id == incident_id,
                        TestExecution.project_id == project_id,
                    )
                ).scalar_one()
            )
            latest_execution = db.execute(
                select(TestExecution)
                .join(
                    RegressionTest,
                    TestExecution.regression_test_id == RegressionTest.id,
                )
                .where(
                    RegressionTest.project_id == project_id,
                    RegressionTest.incident_id == incident_id,
                    TestExecution.project_id == project_id,
                )
                .order_by(TestExecution.created_at.desc(), TestExecution.id.desc())
                .limit(1)
            ).scalar_one_or_none()

            verification_count = int(
                db.execute(
                    select(func.count(FixVerification.id)).where(
                        FixVerification.project_id == project_id,
                        FixVerification.incident_id == incident_id,
                    )
                ).scalar_one()
            )
            latest_verification = db.execute(
                select(FixVerification)
                .where(
                    FixVerification.project_id == project_id,
                    FixVerification.incident_id == incident_id,
                )
                .order_by(FixVerification.created_at.desc(), FixVerification.id.desc())
                .limit(1)
            ).scalar_one_or_none()
        except (ProjectNotFoundError, IncidentNotFoundError):
            raise
        except SQLAlchemyError as exc:
            logger.warning("Failed loading workflow status (%s).", type(exc).__name__)
            raise DatabaseOperationError("Failed to load workflow status.") from exc

        workflow_stage = _derive_workflow_stage(
            latest_investigation=latest_investigation,
            test_counts=test_counts,
            latest_generated_test=latest_generated_test,
            latest_approved_test=latest_approved_test,
            latest_approved_unexecuted=latest_approved_unexecuted,
            latest_execution=latest_execution,
            latest_verification=latest_verification,
        )
        allowed_next_actions = _derive_allowed_next_actions(
            incident_status=incident.status,
            workflow_stage=workflow_stage,
            latest_investigation=latest_investigation,
            test_counts=test_counts,
            latest_execution=latest_execution,
            latest_verification=latest_verification,
        )

        return WorkflowStatusResponse(
            incident=IncidentResponse.model_validate(incident),
            incident_status=incident.status,
            workflow_stage=workflow_stage,
            github_repository=(
                GitHubRepositoryResponse.model_validate(github_repo)
                if github_repo is not None
                else None
            ),
            linked_log_count=linked_log_count,
            investigation_count=investigation_count,
            latest_investigation=(
                InvestigationResponse.model_validate(latest_investigation)
                if latest_investigation is not None
                else None
            ),
            regression_test_counts=test_counts,
            execution_count=execution_count,
            latest_execution=(
                TestExecutionResponse.model_validate(latest_execution)
                if latest_execution is not None
                else None
            ),
            verification_count=verification_count,
            latest_verification=(
                FixVerificationResponse.model_validate(latest_verification)
                if latest_verification is not None
                else None
            ),
            allowed_next_actions=allowed_next_actions,
        )
