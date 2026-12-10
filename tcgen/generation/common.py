"""Shared helpers for creating valid schema-shaped test cases."""

from __future__ import annotations

from app.models import Priority, Requirement, TestCase, TestCaseType, TestSource


def make_case(
    requirement: Requirement,
    title: str,
    case_type: TestCaseType,
    steps: list[str],
    test_data: dict[str, str | int | float | bool | None],
    expected: str,
    priority: Priority | None = None,
) -> TestCase:
    """Build one complete, schema-validated algorithm-generated case."""
    return TestCase(
        tc_id="TC_GEN_0001",
        requirement_id=requirement.requirement_id,
        title=title,
        type=case_type,
        preconditions=["The application is available and the required test account is prepared."],
        steps=[f"{index}. {step}" for index, step in enumerate(steps, start=1)],
        test_data=test_data,
        expected_result=expected,
        priority=priority or default_priority(requirement, case_type),
        source=TestSource.ALGORITHM,
    )


def default_priority(requirement: Requirement, case_type: TestCaseType) -> Priority:
    modal = next((item.value for item in requirement.constraints if item.operator == "modal_strength"), None)
    if modal == "recommended":
        return Priority.MEDIUM
    if modal == "mandatory" and case_type in {TestCaseType.BOUNDARY, TestCaseType.NEGATIVE}:
        return Priority.HIGH
    return Priority.MEDIUM


def expected_for_valid(valid: bool) -> str:
    return "The application accepts the input and completes the required action." if valid else "The application rejects the input and displays a clear validation error."
