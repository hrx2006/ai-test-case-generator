"""Generic positive, negative, and edge cases keyed to common input field names."""

from __future__ import annotations

from app.models import Priority, Requirement, TestCase, TestCaseType
from tcgen.generation.common import make_case
from tcgen.generation.data import invalid_value, valid_value


def generate_template_cases(requirement: Requirement) -> list[TestCase]:
    """Generate realistic positive data and common field-specific edge inputs."""
    cases: list[TestCase] = []
    required_fields = {item.subject for item in requirement.constraints if item.operator == "required" and item.subject}
    count_fields = {item.subject for item in requirement.constraints if item.operator == "count_threshold" and item.subject}
    for input_field in requirement.input_fields:
        field = input_field.name
        # Attempt counters describe scenario state, not a user-entered form
        # field. Their cases belong to the threshold generator.
        if field in count_fields or (field == "attempts" and any(item.operator == "count_threshold" for item in requirement.constraints)):
            continue
        value = valid_value(field, _constraint_for(requirement, field))
        cases.append(make_case(
            requirement,
            f"Submit a valid {field}",
            TestCaseType.FUNCTIONAL,
            [f"Enter a valid {field} value.", "Submit the value."],
            {field: value},
            "The application accepts the valid value and completes the requested action.",
        ))
        if field in required_fields:
            for kind, label in [("empty", "empty"), ("whitespace", "whitespace-only"), ("null", "null")]:
                test_data = {field: invalid_value(field, _constraint_for(requirement, field), kind)}
                if kind == "whitespace":
                    # The unchanged schema strips whitespace-only string values.
                    test_data[f"{field}_whitespace_only"] = True
                cases.append(make_case(
                    requirement,
                    f"Reject {label} {field}",
                    TestCaseType.NEGATIVE,
                    [f"Leave {field} as {label}.", "Submit the form."],
                    test_data,
                    f"The application rejects the missing {field} and explains that it is required.",
                    Priority.HIGH if _mandatory(requirement) else Priority.LOW,
                ))
        elif field in {"password", "email", "username", "phone", "date", "amount", "age"}:
            for kind, label in [("special_characters", "special characters"), ("long", "very long input"), ("spaces_around", "leading and trailing spaces")]:
                test_data = {field: invalid_value(field, _constraint_for(requirement, field), kind)}
                if kind == "spaces_around":
                    # Test runner can apply the spaces; Pydantic normalizes stored strings.
                    test_data[f"{field}_surrounding_spaces"] = True
                cases.append(make_case(
                    requirement,
                    f"Handle {label} in {field}",
                    TestCaseType.EDGE,
                    [f"Enter {label} for {field}.", "Submit the value."],
                    test_data,
                    "The application handles the edge input safely and returns a defined validation result.",
                    Priority.LOW,
                ))
    return cases


def _constraint_for(requirement: Requirement, field: str):
    return next((item for item in requirement.constraints if item.subject == field), None)


def _mandatory(requirement: Requirement) -> bool:
    return any(item.operator == "modal_strength" and item.value == "mandatory" for item in requirement.constraints)
