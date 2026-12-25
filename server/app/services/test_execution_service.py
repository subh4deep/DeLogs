"""Orchestration service for isolated execution of APPROVED regression tests."""

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.enums import RegressionTestStatus, TestExecutionStatus
from app.models.incident import Incident
from app.models.project import Project
from app.models.regression_test import RegressionTest
from app.models.test_execution import TestExecution
from app.schemas.test_execution import TestExecutionListResponse, TestExecutionResponse
from app.services.incident_service import IncidentNotFoundError
from app.services.log_service import DatabaseOperationError, ProjectNotFoundError
from app.services.regression_test_service import RegressionTestNotFoundError
from app.services.regression_test_validator import validate_language_framework
from app.services.sandbox import (
    SandboxExecutionRequest,
    SandboxRunner,
    SandboxUnavailableError,
    UnsupportedRuntimeError,
    get_sandbox_runner,
)

logger = logging.getLogger(__name__)

PUBLIC_SANDBOX_UNAVAILABLE_MESSAGE = "Docker sandbox runner is unavailable."
PUBLIC_UNSUPPORTED_RUNTIME_MESSAGE = "Requested runtime is unsupported by the sandbox runner."


class TestNotApprovedError(Exception):
    """Raised when execution is requested for a non-APPROVED regression test."""

    __test__ = False


class TestExecutionNotFoundError(Exception):
    """Raised when an execution record does not exist for the requested test/project."""

    __test__ = False


class SandboxUnavailableWithExecutionError(SandboxUnavailableError):
    """SandboxUnavailableError carrying the exact committed ERROR execution ID."""

    def __init__(self, message: str, *, execution_id: uuid.UUID) -> None:
        super().__init__(message)
        self.execution_id = execution_id


class UnsupportedRuntimeWithExecutionError(UnsupportedRuntimeError):
    """UnsupportedRuntimeError carrying the exact committed ERROR execution ID."""

    def __init__(self, message: str, *, execution_id: uuid.UUID) -> None:
        super().__init__(message)
        self.execution_id = execution_id


class TestExecutionService:
    """Coordinates approval checks, sandbox execution, and immutable history persistence."""

    __test__ = False

    def __init__(self, *, runner: SandboxRunner | None = None) -> None:
        self._runner = runner
        self._settings = get_settings()

    def _get_verified_test(
        self,
        db: Session,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
        test_id: uuid.UUID,
    ) -> RegressionTest:
        if (
            db.execute(select(Project.id).where(Project.id == project_id)).scalar_one_or_none()
            is None
        ):
            raise ProjectNotFoundError(f"Project '{project_id}' was not found.")

        if (
            db.execute(
                select(Incident.id).where(
                    Incident.id == incident_id,
                    Incident.project_id == project_id,
                )
            ).scalar_one_or_none()
            is None
        ):
            raise IncidentNotFoundError(
                f"Incident '{incident_id}' was not found in project '{project_id}'."
            )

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
        return test_record

    def execute_approved_test(
        self,
        db: Session,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
        test_id: uuid.UUID,
        *,
        runner: SandboxRunner | None = None,
    ) -> TestExecution:
        """Execute an APPROVED regression test inside the isolated Docker sandbox."""
        try:
            test_record = self._get_verified_test(db, project_id, incident_id, test_id)
        except (ProjectNotFoundError, IncidentNotFoundError, RegressionTestNotFoundError):
            raise
        except SQLAlchemyError as exc:
            logger.warning("Failed loading regression test (%s).", type(exc).__name__)
            raise DatabaseOperationError("Failed to load regression test.") from exc

        if test_record.status != RegressionTestStatus.APPROVED:
            raise TestNotApprovedError(
                f"Only APPROVED regression tests can be executed (current status: "
                f"'{test_record.status.value}')."
            )

        # Validate language/framework server-side before creating any execution record.
        try:
            language, framework = validate_language_framework(
                test_record.language,
                test_record.framework,
            )
        except Exception as exc:
            raise UnsupportedRuntimeError(str(exc)) from exc

        active_runner = runner or self._runner or get_sandbox_runner()

        # Persist QUEUED -> RUNNING before invoking the sandbox so every attempt is audited.
        now = datetime.now(timezone.utc)
        execution = TestExecution(
            id=uuid.uuid4(),
            regression_test_id=test_record.id,
            project_id=project_id,
            status=TestExecutionStatus.QUEUED,
            stdout="",
            stderr="",
            created_at=now,
        )
        try:
            db.add(execution)
            db.commit()
            db.refresh(execution)

            execution.status = TestExecutionStatus.RUNNING
            execution.started_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(execution)
        except SQLAlchemyError as exc:
            db.rollback()
            logger.warning("Failed creating execution record (%s).", type(exc).__name__)
            raise DatabaseOperationError("Failed to create execution record.") from exc

        sandbox_request = SandboxExecutionRequest(
            execution_id=str(execution.id),
            language=language,
            framework=framework,
            test_code=test_record.test_code,
            timeout_seconds=self._settings.sandbox_timeout_seconds,
            cpus=self._settings.sandbox_cpus,
            memory_mb=self._settings.sandbox_memory_mb,
            pids_limit=self._settings.sandbox_pids_limit,
            max_output_bytes=self._settings.sandbox_max_output_bytes,
        )

        try:
            result = active_runner.execute(sandbox_request)
        except SandboxUnavailableError as exc:
            execution.status = TestExecutionStatus.ERROR
            execution.error_message = PUBLIC_SANDBOX_UNAVAILABLE_MESSAGE
            execution.completed_at = datetime.now(timezone.utc)
            try:
                db.commit()
            except SQLAlchemyError:
                db.rollback()
                raise SandboxUnavailableError(PUBLIC_SANDBOX_UNAVAILABLE_MESSAGE) from exc
            raise SandboxUnavailableWithExecutionError(
                PUBLIC_SANDBOX_UNAVAILABLE_MESSAGE,
                execution_id=execution.id,
            ) from exc
        except UnsupportedRuntimeError as exc:
            execution.status = TestExecutionStatus.ERROR
            execution.error_message = PUBLIC_UNSUPPORTED_RUNTIME_MESSAGE
            execution.completed_at = datetime.now(timezone.utc)
            try:
                db.commit()
            except SQLAlchemyError:
                db.rollback()
                raise UnsupportedRuntimeError(PUBLIC_UNSUPPORTED_RUNTIME_MESSAGE) from exc
            raise UnsupportedRuntimeWithExecutionError(
                PUBLIC_UNSUPPORTED_RUNTIME_MESSAGE,
                execution_id=execution.id,
            ) from exc

        execution.status = result.status
        execution.exit_code = result.exit_code
        execution.stdout = result.stdout
        execution.stderr = result.stderr
        execution.duration_ms = result.duration_ms
        execution.error_message = result.error_message
        execution.completed_at = datetime.now(timezone.utc)

        try:
            db.commit()
            db.refresh(execution)
            return execution
        except SQLAlchemyError as exc:
            db.rollback()
            logger.warning("Failed persisting execution result (%s).", type(exc).__name__)
            raise DatabaseOperationError("Failed to persist execution result.") from exc

    def list_executions(
        self,
        db: Session,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
        test_id: uuid.UUID,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> TestExecutionListResponse:
        """Return paginated execution history for a regression test, newest first."""
        try:
            self._get_verified_test(db, project_id, incident_id, test_id)
            conditions = [
                TestExecution.project_id == project_id,
                TestExecution.regression_test_id == test_id,
            ]
            total = int(
                db.execute(select(func.count(TestExecution.id)).where(*conditions)).scalar_one()
            )
            rows = (
                db.execute(
                    select(TestExecution)
                    .where(*conditions)
                    .order_by(TestExecution.created_at.desc(), TestExecution.id.desc())
                    .limit(limit)
                    .offset(offset)
                )
                .scalars()
                .all()
            )
        except (ProjectNotFoundError, IncidentNotFoundError, RegressionTestNotFoundError):
            raise
        except SQLAlchemyError as exc:
            logger.warning("Failed listing test executions (%s).", type(exc).__name__)
            raise DatabaseOperationError("Failed to list test executions.") from exc

        return TestExecutionListResponse(
            items=[TestExecutionResponse.model_validate(row) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    def get_execution(
        self,
        db: Session,
        project_id: uuid.UUID,
        incident_id: uuid.UUID,
        test_id: uuid.UUID,
        execution_id: uuid.UUID,
    ) -> TestExecution:
        """Fetch a single execution record verified against project, incident, and test."""
        try:
            self._get_verified_test(db, project_id, incident_id, test_id)
            record = db.execute(
                select(TestExecution).where(
                    TestExecution.id == execution_id,
                    TestExecution.project_id == project_id,
                    TestExecution.regression_test_id == test_id,
                )
            ).scalar_one_or_none()
            if record is None:
                raise TestExecutionNotFoundError(
                    f"Execution '{execution_id}' was not found for regression test '{test_id}'."
                )
            return record
        except (
            ProjectNotFoundError,
            IncidentNotFoundError,
            RegressionTestNotFoundError,
            TestExecutionNotFoundError,
        ):
            raise
        except SQLAlchemyError as exc:
            logger.warning("Failed fetching test execution (%s).", type(exc).__name__)
            raise DatabaseOperationError("Failed to fetch test execution.") from exc
