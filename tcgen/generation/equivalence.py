"""Equivalence partition representatives for common structured constraints."""

from __future__ import annotations

from app.models import Requirement, TestCase, TestCaseType
from tcgen.generation.common import make_case
from tcgen.generation.data import invalid_value, valid_value


def generate_equivalence_cases(requirement: Requirement) -> list[TestCase]:
    """Generate one representative for valid and invalid input classes."""
    cases: list[TestCase] = []
    for constraint in requirement.constraints:
        field = constraint.subject or (requirement.input_fields[0].name if requirement.input_fields else "input")
        representatives: list[tuple[str, str | int | float | bool | None, bool]] = []
        op, value = constraint.operator, constraint.value
        if op == "enum" and isinstance(value, str):
            allowed = [item.strip() for item in value.split("|") if item.strip()]
            representatives.extend((f"allowed value {allowed_value}", allowed_value, True) for allowed_value in allowed)
            representatives.append(("not an allowed value", invalid_value(field, constraint, "invalid_enum"), False))
        elif op == "format":
            valid, invalid = _format_examples(str(value), field, constraint)
            representatives.extend([("valid format", valid, True), ("invalid format", invalid, False)])
        elif op in {"range_inclusive", "minimum", "maximum", "greater_than", "less_than"}:
            representatives.extend(_range_representatives(constraint))
            representatives.append(("wrong data type", invalid_value(field, constraint, "wrong_type"), False))
            representatives.append(("empty value", invalid_value(field, constraint, "empty"), False))
        elif op.startswith("length_"):
            representatives.extend(_length_representatives(constraint))
            representatives.append(("empty value", invalid_value(field, constraint, "empty"), False))
        elif op == "required":
            representatives.extend([
                ("non-empty value", valid_value(field, constraint), True),
                ("empty value", invalid_value(field, constraint, "empty"), False),
                ("whitespace-only value", invalid_value(field, constraint, "whitespace"), False),
                ("null value", invalid_value(field, constraint, "null"), False),
            ])

        for label, data, valid in representatives:
            case_type = TestCaseType.FUNCTIONAL if valid else TestCaseType.NEGATIVE
            test_data = {field: data}
            if label == "whitespace-only value":
                # Stage 1's unchanged str_strip_whitespace config normalizes this string to "".
                test_data[f"{field}_whitespace_only"] = True
            cases.append(make_case(
                requirement,
                f"{field.title()} equivalence class: {label}",
                case_type,
                [f"Enter {label} for {field}.", "Submit the value."],
                test_data,
                "The application accepts the representative value." if valid else "The application rejects the representative value with a validation error.",
            ))
    return cases


def _range_representatives(constraint) -> list[tuple[str, float, bool]]:
    op, value = constraint.operator, constraint.value
    if op == "range_inclusive" and isinstance(value, str) and "-" in value:
        low, high = (float(item) for item in value.split("-", 1))
        return [("below range", low - 1, False), ("in range", (low + high) / 2, True), ("above range", high + 1, False)]
    if isinstance(value, (int, float)):
        n = float(value)
        if op in {"minimum", "greater_than"}:
            return [("below minimum", n - 1, False), ("valid minimum class", n if op == "minimum" else n + 1, True)]
        if op in {"maximum", "less_than"}:
            return [("valid maximum class", n if op == "maximum" else n - 1, True), ("above maximum", n + 1, False)]
    return []


def _length_representatives(constraint) -> list[tuple[str, str, bool]]:
    op, value = constraint.operator, constraint.value
    if op == "length_range" and isinstance(value, str) and "-" in value:
        low, high = (int(item) for item in value.split("-", 1))
    elif isinstance(value, int):
        low, high = (value, None) if op == "length_min" else (None, value)
    else:
        return []
    if low is not None and high is not None:
        return [("below range", "x" * max(0, low - 1), False), ("in range", "x" * low, True),
                ("above range", "x" * (high + 1), False)]
    if low is not None:
        return [("below minimum", "x" * max(0, low - 1), False), ("valid length", "x" * low, True)]
    return [("valid length", "x" * high, True), ("above maximum", "x" * (high + 1), False)]


def _format_examples(format_name: str, field: str, constraint) -> tuple[str, str]:
    formats = {
        "email": (valid_value("email", constraint), invalid_value("email", constraint, "invalid_format")),
        "phone": (valid_value("phone", constraint), invalid_value("phone", constraint, "invalid_format")),
        "date": (valid_value("date", constraint), invalid_value("date", constraint, "invalid_format")),
        "numeric_only": ("123456", "12A456"),
        "alphanumeric": ("User123", "User!*"),
    }
    return formats.get(format_name, (valid_value(field, constraint) or "valid-value", invalid_value(field, constraint, "invalid_format")))
