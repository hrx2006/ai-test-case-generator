"""Tests for boundary, equivalence, decision-table, template, and engine behavior."""

from app.models import Priority, Requirement, TestCase as CaseModel, TestCaseType as CaseType
from app.models.requirement import Constraint, InputField
from tcgen.generation.boundary import generate_boundary_cases
from tcgen.generation.decision_table import generate_decision_table_cases
from tcgen.generation.engine import generate_all, generate_for_requirement
from tcgen.generation.equivalence import generate_equivalence_cases
from tcgen.generation.templates import generate_template_cases
from tcgen.parsing import parse_requirement


def requirement(
    req_id: str = "FR-1",
    *,
    constraints: list[Constraint] | None = None,
    fields: list[str] | None = None,
    conditions: list[str] | None = None,
    needs_review: bool = False,
) -> Requirement:
    return Requirement(
        requirement_id=req_id,
        raw_text="The system must validate the supplied input.",
        constraints=constraints or [],
        input_fields=[InputField(name=field) for field in (fields or [])],
        conditions=conditions or [],
        needs_review=needs_review,
        review_reason="Unclear acceptance criteria." if needs_review else None,
    )


def test_bva_range_has_exactly_six_expected_length_values() -> None:
    req = requirement(
        fields=["password"],
        constraints=[Constraint(subject="password", operator="length_range", value="8-16", description="8 to 16 characters")],
    )

    cases = generate_boundary_cases(req)

    assert len(cases) == 6
    assert [case.test_data["password_length"] for case in cases] == [7, 8, 9, 15, 16, 17]
    assert [case.type for case in cases] == [
        CaseType.NEGATIVE, CaseType.BOUNDARY, CaseType.BOUNDARY,
        CaseType.BOUNDARY, CaseType.BOUNDARY, CaseType.NEGATIVE,
    ]


def test_numeric_bva_keeps_both_inclusive_endpoints() -> None:
    req = requirement(
        fields=["amount"],
        constraints=[Constraint(subject="amount", operator="range_inclusive", value="1-10000", description="from 1 to 10000")],
    )

    cases = generate_boundary_cases(req)

    assert [case.test_data["amount"] for case in cases] == [0, 1, 2, 9999, 10000, 10001]
    assert [case.type for case in cases] == [
        CaseType.NEGATIVE, CaseType.BOUNDARY, CaseType.BOUNDARY,
        CaseType.BOUNDARY, CaseType.BOUNDARY, CaseType.NEGATIVE,
    ]


def test_bva_handles_one_sided_min_and_maximum() -> None:
    minimum = requirement(constraints=[Constraint(subject="age", operator="minimum", value=18, description="at least 18")])
    maximum = requirement(constraints=[Constraint(subject="amount", operator="maximum", value=500, description="at most 500")])

    assert len(generate_boundary_cases(minimum)) == 3
    assert [case.test_data["age"] for case in generate_boundary_cases(minimum)] == [17, 18, 19]
    assert [case.test_data["amount"] for case in generate_boundary_cases(maximum)] == [499, 500, 501]


def test_equivalence_enum_includes_each_allowed_and_one_invalid_value() -> None:
    req = requirement(constraints=[Constraint(subject="role", operator="enum", value="admin | editor | viewer", description="one of admin, editor, viewer")])

    cases = generate_equivalence_cases(req)

    assert [case.test_data["role"] for case in cases] == ["admin", "editor", "viewer", "not-an-allowed-value"]
    assert cases[-1].type is CaseType.NEGATIVE


def test_equivalence_formats_have_valid_and_invalid_representatives() -> None:
    for field, format_name in [("email", "email"), ("phone", "phone"), ("date", "date"), ("amount", "numeric_only")]:
        req = requirement(
            fields=[field],
            constraints=[Constraint(subject=field, operator="format", value=format_name, description=f"{field} format")],
        )
        cases = generate_equivalence_cases(req)
        assert len(cases) == 2
        assert cases[0].type is CaseType.FUNCTIONAL
        assert cases[1].type is CaseType.NEGATIVE


def test_required_field_includes_empty_whitespace_and_null() -> None:
    req = requirement(
        fields=["email"],
        constraints=[
            Constraint(subject="email", operator="required", value=True, description="email is required"),
            Constraint(subject=None, operator="modal_strength", value="mandatory", description="must"),
        ],
    )

    cases = generate_equivalence_cases(req)

    assert {case.test_data["email"] for case in cases[1:]} == {"", None}
    assert cases[2].test_data["email_whitespace_only"] is True
    assert "@" in cases[0].test_data["email"]
    template_cases = generate_template_cases(req)
    assert len(template_cases) == 4
    assert all(case.priority is Priority.HIGH for case in template_cases[1:])
    assert template_cases[2].test_data["email_whitespace_only"] is True


def test_edge_template_marks_surrounding_spaces_explicitly() -> None:
    cases = generate_template_cases(requirement(fields=["username"]))

    assert len(cases) == 4
    assert cases[-1].test_data["username_surrounding_spaces"] is True


def test_decision_table_for_two_conditions_has_four_combinations() -> None:
    req = requirement(conditions=["if the customer is authenticated and the account is active"])

    cases = generate_decision_table_cases(req)

    assert len(cases) == 4
    assert sum(case.type is CaseType.FUNCTIONAL for case in cases) == 1


def test_lockout_threshold_tests_n_minus_one_n_and_n_plus_one() -> None:
    req = requirement(
        fields=["attempts"],
        constraints=[Constraint(subject="attempts", operator="count_threshold", value=3, description="after 3 failed attempts")],
    )

    cases = generate_decision_table_cases(req)

    assert [case.test_data["attempts"] for case in cases] == [2, 3, 4]


def test_retry_threshold_does_not_invent_account_locking() -> None:
    req = parse_requirement("3.2.3", "If payment processing fails, the system must retry after 3 failed attempts.")

    cases = generate_decision_table_cases(req)
    count_cases = [case for case in cases if "attempts" in case.test_data]

    assert [case.test_data["attempts"] for case in count_cases] == [2, 3, 4]
    assert "No retry" in count_cases[0].expected_result
    assert "triggers a retry" in count_cases[1].expected_result
    assert "account is locked" not in " ".join(case.expected_result for case in count_cases).casefold()
    assert "additional retries is not specified" in count_cases[2].expected_result


def test_rejecting_greater_than_boundary_generates_correct_acceptance_points() -> None:
    req = parse_requirement("3.2.6", "The system must reject a payment greater than 5000 and accept an amount at most 5000.")

    cases = generate_boundary_cases(req)
    by_value = {case.test_data["amount"]: case.expected_result for case in cases}

    assert "accepts 4999" in by_value[4999]
    assert "accepts 5000" in by_value[5000]
    assert "rejects 5001" in by_value[5001]


def test_requirement_needing_review_yields_no_cases() -> None:
    req = requirement(needs_review=True)

    assert generate_for_requirement(req) == []


def test_per_requirement_ids_are_sequential() -> None:
    req = requirement(
        fields=["age"],
        constraints=[Constraint(subject="age", operator="minimum", value=18, description="at least 18")],
    )

    cases = generate_for_requirement(req)

    assert [case.tc_id for case in cases] == [f"TC_{index:03d}" for index in range(1, len(cases) + 1)]


def test_engine_assigns_unique_sequential_ids_and_valid_schema() -> None:
    req = requirement(
        fields=["password"],
        constraints=[
            Constraint(subject="password", operator="length_range", value="8-16", description="8 to 16 characters"),
            Constraint(subject=None, operator="modal_strength", value="mandatory", description="shall"),
        ],
    )

    cases = generate_all([req, req.model_copy(update={"requirement_id": "FR-2"})])

    assert [case.tc_id for case in cases] == [f"TC_{index:03d}" for index in range(1, len(cases) + 1)]
    assert all(isinstance(CaseModel.model_validate(case.model_dump()), CaseModel) for case in cases)
    assert all(case.source.value == "algorithm" for case in cases)


def test_generation_is_reproducible() -> None:
    req = requirement(
        fields=["email"],
        constraints=[Constraint(subject="email", operator="format", value="email", description="valid email format")],
    )

    first = [case.model_dump(mode="json") for case in generate_all([req])]
    second = [case.model_dump(mode="json") for case in generate_all([req])]

    assert first == second
