"""Deterministic Fix Verification Engine connecting executions to auditable reports."""

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.enums import (
    RegressionTestStatus,
    TestExecutionStatus,
    VerificationStatus,
)
from app.models.fix_verification import FixVerification
from app.models.incident import Incident
from app.models.investigation import Investigation
from app.models.project import Project
from app.models.regression_test import RegressionTest
from app.models.test_execution import TestExecution
from app.schemas.verification import (
    FixVerificationListResponse,
    FixVerificationResponse,
    VerificationDetails,
    VerificationEvidence,
)
from app.services.incident_service import IncidentNotFoundError
from app.services.investigation_context_service import redact_secrets
from app.services.log_service import DatabaseOperationError, ProjectNotFoundError
from app.services.regression_test_service import RegressionTestNotFoundError
from app.services.test_execution_service import (
    TestExecutionNotFoundError,
    TestNotApprovedError,
)

logger = logging.getLogger(__name__)

_MAX_EXCERPT_CHARS = 2_000
_SCOPE_STATEMENT = (
    "Verification evaluates only the recorded isolated Docker sandbox execution of the "
    "approved regression test against the available test context. Production behavior "
    "has not been independently verified."
)

_COMMON_LIMITATIONS: tuple[str, ...] = (
    "Production behavior has not been independently verified.",
    "Passing an isolated sandbox test does not confirm the production incident is resolved.",
    "Incident status is never changed automatically by verification.",
)


class FixVerificationNotFoundError(Exception):
    """Raised when a verification record does not exist for the incident/project."""


def _excerpt_and_redact(text: str | None) -> str:
    if not text:
        return ""
    redacted = redact_secrets(text)
    if len(redacted) <= _MAX_EXCERPT_CHARS:
        return redacted
    return redacted[:_MAX_EXCERPT_CHARS] + "\n... [truncated]"


def _sanitize_error_message(error_message: str | None) -> str | None:
    if not error_message:
        return None
    redacted = redact_secrets(error_message)
    # Strip internal Docker container identifiers if present.
    if "docker.sock" in redacted.lower() or "delogs-sandbox-" in redacted.lower():
        return "Sandbox runtime encountered an internal infrastructure error."
    return redacted


def evaluate_verification_outcome(
    execution_status: TestExecutionStatus,
    *,
    has_investigation: bool,
    has_supporting_evidence: bool,
) -> tuple[VerificationStatus, str, list[str]]:
    """Apply deterministic verification rules without LLM overrides."""
    limitations = list(_COMMON_LIMITATIONS)

    if not has_investigation:
        limitations.append("Associated investigation record is missing.")
        return (
            VerificationStatus.INCONCLUSIVE,
            "Verification is inconclusive because the associated investigation record "
            "is missing. Execution outcome alone is insufficient for verification.",
            limitations,
        )

    if not has_supporting_evidence:
        limitations.append(
            "Associated investigation lacks supporting log and source-code evidence."
        )
        return (
            VerificationStatus.INCONCLUSIVE,
            "Verification is inconclusive because the associated investigation lacks "
            "supporting log and source-code evidence.",
            limitations,
        )

    if execution_status == TestExecutionStatus.PASSED:
        return (
            VerificationStatus.VERIFIED,
            "Regression test passed successfully in the isolated Docker sandbox. "
            "This confirms the supplied test passed against the available test context. "
            "Production behavior has not been independently verified.",
            limitations,
        )

    if execution_status == TestExecutionStatus.FAILED:
        limitations.append(
            "Review sandbox stderr/stdout to determine whether the failure reflects "
            "an unfixed bug or an issue in the generated test itself."
        )
        return (
            VerificationStatus.NOT_VERIFIED,
            "Regression test failed in the isolated Docker sandbox (non-zero exit code). "
            "The supplied test did not pass against the available test context.",
            limitations,
        )

    if execution_status == TestExecutionStatus.TIMED_OUT:
        limitations.append(
            "Execution timed out; a timeout does not prove the fix is incorrect or effective."
        )
        return (
            VerificationStatus.INCONCLUSIVE,
            "Verification is inconclusive because sandbox execution timed out before "
            "completing. A timeout does not prove the fix is incorrect.",
            limitations,
        )

    if execution_status == TestExecutionStatus.ERROR:
        limitations.append(
            "Sandbox encountered a runtime or infrastructure error; infrastructure "
            "failures are not treated as failed regression tests."
        )
        return (
            VerificationStatus.INCONCLUSIVE,
            "Verification is inconclusive because sandbox execution encountered a "
            "runtime or infrastructure error.",
            limitations,
        )

    limitations.append(
        f"Execution status '{execution_status.value}' is not a terminal result."
    )
    return (
        VerificationStatus.INCONCLUSIVE,
        "Verification is inconclusive because the referenced execution has not yet "
        "completed.",
        limitations,
    )


class FixVerificationService:
    """Service evaluating recorded executions and persisting immutable verification reports."""

    def _ensure_project_incident(
        self,
        db: Session,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
    ) -> Incident:
        if (
            db.execute(select(Project.id).where(Project.id == project_id)).scalar_one_or_none()
            is None
        ):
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

    def verify_execution(
        self,
        db: Session,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
        test_id: uuid.UUID,
        execution_id: uuid.UUID,
    ) -> FixVerification:
        """Deterministically verify an existing execution and append a new report record.

        Policy: Every POST creates a new immutable FixVerification record to preserve
        a complete audit history. Previous verifications and incident status are never
        modified. No tests or LLM calls are executed.
        """
        try:
            self._ensure_project_incident(db, project_id, incident_id)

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
                    f"Only APPROVED regression tests can be verified (current status: "
                    f"'{test_record.status.value}')."
                )

            execution = db.execute(
                select(TestExecution).where(
                    TestExecution.id == execution_id,
                    TestExecution.project_id == project_id,
                    TestExecution.regression_test_id == test_id,
                )
            ).scalar_one_or_none()
            if execution is None:
                raise TestExecutionNotFoundError(
                    f"Execution '{execution_id}' was not found for regression test '{test_id}'."
                )

            investigation = db.execute(
                select(Investigation).where(
                    Investigation.id == test_record.investigation_id,
                    Investigation.incident_id == incident_id,
                )
            ).scalar_one_or_none()
        except (
            ProjectNotFoundError,
            IncidentNotFoundError,
            RegressionTestNotFoundError,
            TestNotApprovedError,
            TestExecutionNotFoundError,
        ):
            raise
        except SQLAlchemyError as exc:
            logger.warning("Failed loading verification inputs (%s).", type(exc).__name__)
            raise DatabaseOperationError("Failed to load verification inputs.") from exc

        log_evidence_count = len(investigation.evidence or []) if investigation else 0
        source_evidence_count = len(investigation.source_evidence or []) if investigation else 0
        has_supporting_evidence = (log_evidence_count + source_evidence_count) > 0

        status_result, summary, limitations = evaluate_verification_outcome(
            execution.status,
            has_investigation=investigation is not None,
            has_supporting_evidence=has_supporting_evidence,
        )

        details = VerificationDetails(
            scope_statement=_SCOPE_STATEMENT,
            production_verified=False,
            execution_status=execution.status,
            evidence=VerificationEvidence(
                execution_status=execution.status,
                exit_code=execution.exit_code,
                duration_ms=execution.duration_ms,
                stdout_excerpt=_excerpt_and_redact(execution.stdout),
                stderr_excerpt=_excerpt_and_redact(execution.stderr),
                error_message=_sanitize_error_message(execution.error_message),
                language=test_record.language,
                framework=test_record.framework,
                target_file=test_record.target_file,
                target_function=test_record.target_function,
                related_log_evidence_count=log_evidence_count,
                related_source_file_count=source_evidence_count,
                investigation_confidence_score=(
                    investigation.confidence_score if investigation else None
                ),
            ),
            limitations=limitations,
        )

        record = FixVerification(
            id=uuid.uuid4(),
            project_id=project_id,
            incident_id=incident_id,
            investigation_id=test_record.investigation_id,
            regression_test_id=test_record.id,
            test_execution_id=execution.id,
            status=status_result,
            summary=summary,
            verification_details=details.model_dump(mode="json"),
            created_at=datetime.now(timezone.utc),
        )

        try:
            db.add(record)
            db.commit()
            db.refresh(record)
            return record
        except SQLAlchemyError as exc:
            db.rollback()
            logger.warning("Failed persisting fix verification (%s).", type(exc).__name__)
            raise DatabaseOperationError("Failed to persist fix verification.") from exc

    def list_verifications(
        self,
        db: Session,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> FixVerificationListResponse:
        """List historical verification reports for an incident, newest first."""
        try:
            self._ensure_project_incident(db, project_id, incident_id)
            conditions = [
                FixVerification.project_id == project_id,
                FixVerification.incident_id == incident_id,
            ]
            total = int(
                db.execute(
                    select(func.count(FixVerification.id)).where(*conditions)
                ).scalar_one()
            )
            rows = (
                db.execute(
                    select(FixVerification)
                    .where(*conditions)
                    .order_by(FixVerification.created_at.desc(), FixVerification.id.desc())
                    .limit(limit)
                    .offset(offset)
                )
                .scalars()
                .all()
            )
        except (ProjectNotFoundError, IncidentNotFoundError):
            raise
        except SQLAlchemyError as exc:
            logger.warning("Failed listing fix verifications (%s).", type(exc).__name__)
            raise DatabaseOperationError("Failed to list fix verifications.") from exc

        return FixVerificationListResponse(
            items=[FixVerificationResponse.model_validate(row) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    def get_verification(
        self,
        db: Session,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
        verification_id: uuid.UUID,
    ) -> FixVerification:
        """Fetch a single verification report verified against project and incident."""
        try:
            self._ensure_project_incident(db, project_id, incident_id)
            record = db.execute(
                select(FixVerification).where(
                    FixVerification.id == verification_id,
                    FixVerification.project_id == project_id,
                    FixVerification.incident_id == incident_id,
                )
            ).scalar_one_or_none()
            if record is None:
                raise FixVerificationNotFoundError(
                    f"Verification '{verification_id}' was not found for incident '{incident_id}'."
                )
            return record
        except (ProjectNotFoundError, IncidentNotFoundError, FixVerificationNotFoundError):
            raise
        except SQLAlchemyError as exc:
            logger.warning("Failed fetching fix verification (%s).", type(exc).__name__)
            raise DatabaseOperationError("Failed to fetch fix verification.") from exc
