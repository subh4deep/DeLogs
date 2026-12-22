"""Domain enums shared across SQLAlchemy models."""

from enum import Enum


class LogLevel(str, Enum):
    """Severity level of an ingested log event."""

    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class IncidentStatus(str, Enum):
    """Lifecycle status of a production incident."""

    OPEN = "OPEN"
    INVESTIGATING = "INVESTIGATING"
    RESOLVED = "RESOLVED"


class IncidentSeverity(str, Enum):
    """Impact severity assigned to a production incident."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class RegressionTestType(str, Enum):
    """Category of a generated regression test case."""

    REGRESSION = "regression"
    EDGE_CASE = "edge_case"
    ERROR_HANDLING = "error_handling"
    BOUNDARY = "boundary"


class RegressionTestStatus(str, Enum):
    """Human review lifecycle status of a generated regression test."""

    GENERATED = "GENERATED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class TestExecutionStatus(str, Enum):
    """Lifecycle status of an isolated regression test execution."""

    __test__ = False

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    PASSED = "PASSED"
    FAILED = "FAILED"
    TIMED_OUT = "TIMED_OUT"
    ERROR = "ERROR"


class VerificationStatus(str, Enum):
    """Deterministic outcome of verifying an execution of an approved test."""

    VERIFIED = "VERIFIED"
    NOT_VERIFIED = "NOT_VERIFIED"
    INCONCLUSIVE = "INCONCLUSIVE"
