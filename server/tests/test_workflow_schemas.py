"""Unit tests for Milestone 10 workflow Pydantic schemas."""

import uuid

import pytest
from pydantic import ValidationError

from app.schemas import (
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


def test_workflow_stage_enum_values() -> None:
    assert [s.value for s in WorkflowStage] == [
        "DETECTED",
        "INVESTIGATED",
        "AWAITING_TEST_APPROVAL",
        "READY_FOR_EXECUTION",
        "EXECUTED",
        "VERIFIED",
        "NOT_VERIFIED",
        "INCONCLUSIVE",
    ]


def test_workflow_prepare_request_defaults_and_valid_pairs() -> None:
    default_req = WorkflowPrepareRequest()
    assert default_req.generate_tests is False
    assert default_req.reuse_latest_investigation is True
    assert default_req.language is None
    assert default_req.framework is None
    assert default_req.max_test_cases == 3

    for lang, fw in (
        ("python", "pytest"),
        ("Python", "PyTest"),
        ("javascript", "jest"),
        ("typescript", "jest"),
    ):
        req = WorkflowPrepareRequest(
            generate_tests=True,
            language=lang,
            framework=fw,
            max_test_cases=20,
        )
        assert req.language == lang.strip().lower()
        assert req.framework == fw.strip().lower()
        assert req.max_test_cases == 20


def test_workflow_prepare_request_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        WorkflowPrepareRequest(unexpected_field="boom")  # type: ignore[call-arg]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"generate_tests": True},
        {"generate_tests": True, "language": "python"},
        {"generate_tests": True, "framework": "pytest"},
        {"generate_tests": True, "language": "   ", "framework": "pytest"},
        {"generate_tests": False, "language": "python"},
        {"generate_tests": False, "framework": "pytest"},
        {"generate_tests": True, "language": "python", "framework": "jest"},
        {"generate_tests": True, "language": "javascript", "framework": "pytest"},
        {"generate_tests": True, "language": "java", "framework": "junit"},
        {"generate_tests": False, "language": "go", "framework": "testing"},
    ],
)
def test_workflow_prepare_request_rejects_invalid_language_framework(kwargs: dict) -> None:
    with pytest.raises(ValidationError):
        WorkflowPrepareRequest(**kwargs)


@pytest.mark.parametrize("bad_max", [0, -1, 21, 100])
def test_workflow_prepare_request_max_test_cases_bounds(bad_max: int) -> None:
    with pytest.raises(ValidationError):
        WorkflowPrepareRequest(max_test_cases=bad_max)


def test_workflow_verify_approved_request_validation() -> None:
    tid = uuid.uuid4()
    req = WorkflowVerifyApprovedRequest(regression_test_id=tid)
    assert req.regression_test_id == tid

    with pytest.raises(ValidationError):
        WorkflowVerifyApprovedRequest(regression_test_id=tid, extra_arg=True)  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        WorkflowVerifyApprovedRequest(regression_test_id="not-a-uuid")  # type: ignore[arg-type]


def test_workflow_supporting_schemas_strictness() -> None:
    counts = WorkflowRegressionTestCounts(total=3, generated=1, approved=1, rejected=1)
    assert counts.total == 3
    with pytest.raises(ValidationError):
        WorkflowRegressionTestCounts(total=-1, generated=0, approved=0, rejected=0)
    with pytest.raises(ValidationError):
        WorkflowStepError(step="test", code="ERR", message="msg", secret="x")  # type: ignore[call-arg]

    assert WorkflowTestGenerationStatus.SKIPPED_NO_SOURCE_CONTEXT.value == "SKIPPED_NO_SOURCE_CONTEXT"
    assert WorkflowPrepareResponse is not None
    assert WorkflowVerifyApprovedResponse is not None
    assert WorkflowStatusResponse is not None
