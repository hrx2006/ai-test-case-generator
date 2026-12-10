"""Coverage for rule patterns and cautious vague-requirement handling."""

import pytest

from tcgen.parsing import parse_requirement


def operators(requirement_text: str) -> set[str]:
    parsed = parse_requirement("REQ-TEST", requirement_text)
    return {constraint.operator for constraint in parsed.constraints}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Password must be 8 to 16 characters.", "length_range"),
        ("Password must be at least 8 characters.", "length_min"),
        ("Password must have max 20 characters.", "length_max"),
        ("Password must have exactly 12 characters.", "length_exact"),
        ("Age must be between 18 and 60.", "range_inclusive"),
        ("Amount must be from 1 to 100.", "range_inclusive"),
        ("Age must be greater than 17.", "greater_than"),
        ("Age must be less than 61.", "less_than"),
        ("Age must be at least 18.", "minimum"),
        ("Age must be at most 60.", "maximum"),
        ("Email is required.", "required"),
        ("Email must be provided.", "required"),
        ("Username is mandatory.", "required"),
        ("Name cannot be empty.", "required"),
        ("Email must use a valid email format.", "format"),
        ("Phone must use a valid phone format.", "format"),
        ("Date must use a valid date format.", "format"),
        ("Card number must be numeric-only.", "format"),
        ("Username must be alphanumeric.", "format"),
        ("Role must be one of admin, editor, or viewer.", "enum"),
        ("Lock account after 3 failed attempts.", "count_threshold"),
    ],
)
def test_extracts_each_constraint_rule(text: str, expected: str) -> None:
    assert expected in operators(text)


def test_two_constraints_are_both_extracted() -> None:
    parsed = parse_requirement("FR-1", "The system shall accept an amount from 1 to 10000 and retry after 3 failed attempts.")

    assert {item.operator for item in parsed.constraints} >= {"range_inclusive", "count_threshold", "modal_strength"}


def test_rejecting_values_greater_than_a_limit_extracts_a_maximum() -> None:
    parsed = parse_requirement("3.2.6", "The system must reject a payment greater than 5000 and accept an amount at most 5000.")

    limits = [item for item in parsed.constraints if item.operator in {"greater_than", "maximum"}]
    assert limits
    assert all(item.operator == "maximum" for item in limits)
    assert all(item.value == 5000 for item in limits)


def test_if_condition_stops_before_the_requirement_action() -> None:
    parsed = parse_requirement("3.2.3", "If payment processing fails, the system must retry after 3 failed attempts.")

    assert parsed.conditions == ["If payment processing fails"]
    assert "retry" not in parsed.conditions[0].casefold()


@pytest.mark.parametrize("text", [
    "The system should be fast and user-friendly.",
    "The service must be robust, secure, and appropriate.",
])
def test_vague_requirements_need_review(text: str) -> None:
    parsed = parse_requirement("REQ-VAGUE", text)

    assert parsed.needs_review is True
    assert parsed.review_reason


def test_measurable_requirement_does_not_need_review() -> None:
    parsed = parse_requirement("FR-1", "The system shall accept a password of at least 8 characters.")

    assert parsed.needs_review is False
    assert parsed.action
    assert parsed.constraints


def test_actor_action_object_and_condition_are_extracted() -> None:
    parsed = parse_requirement(
        "FR-2", "If the customer enters an invalid password, the system must lock the account after 3 failed attempts."
    )

    assert parsed.actor == "customer" or parsed.actor == "system"
    assert parsed.action is not None
    assert parsed.object is not None
    assert parsed.conditions
    assert parsed.input_fields


def test_empty_requirement_is_flagged_for_review() -> None:
    parsed = parse_requirement("REQ-EMPTY", "  ")

    assert parsed.needs_review is True
    assert "empty" in (parsed.review_reason or "").lower()


def test_modal_strength_is_detected_without_schema_change() -> None:
    mandatory = parse_requirement("FR-1", "The password must be at least 8 characters.")
    recommended = parse_requirement("FR-2", "The password should be at least 8 characters.")

    assert any(c.operator == "modal_strength" and c.value == "mandatory" for c in mandatory.constraints)
    assert any(c.operator == "modal_strength" and c.value == "recommended" for c in recommended.constraints)
