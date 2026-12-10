"""Boundary Value Analysis for string lengths and numeric ranges."""

from __future__ import annotations

from app.models import Requirement, TestCase, TestCaseType
from tcgen.generation.common import make_case


def generate_boundary_cases(requirement: Requirement) -> list[TestCase]:
    """Generate min-1, min, min+1, max-1, max, and max+1 test points."""
    cases: list[TestCase] = []
    for constraint in requirement.constraints:
        operator, value = constraint.operator, constraint.value
        if operator.startswith("length_"):
            field = constraint.subject or _first_field(requirement)
            bounds = _length_bounds(operator, value)
            if bounds is None:
                continue
            low, high = bounds
            points: list[tuple[int, bool, str]] = []
            if low is not None:
                points.extend([(low - 1, False, "below minimum"), (low, True, "minimum"), (low + 1, True, "above minimum")])
            if high is not None:
                points.extend([(high - 1, True, "below maximum"), (high, True, "maximum"), (high + 1, False, "above maximum")])
            for length, valid, label in _unique(points):
                value_text = _string_of_length(max(0, length))
                cases.append(make_case(
                    requirement,
                    f"{field.title()} length at {label} ({length})",
                    TestCaseType.BOUNDARY if valid else TestCaseType.NEGATIVE,
                    [f"Enter a {field} value with {length} characters.", "Submit the value."],
                    {field: value_text, f"{field}_length": length},
                    f"The application {'accepts' if valid else 'rejects'} the {length}-character {field} value" + ("." if valid else " with a validation error."),
                ))
        elif operator in {"range_inclusive", "minimum", "maximum", "greater_than", "less_than"}:
            field = constraint.subject or _first_field(requirement)
            bounds = _numeric_bounds(operator, value)
            if bounds is None:
                continue
            low, high = bounds
            points = _numeric_points(operator, value, low, high)
            for number, valid, label in _unique(points):
                cases.append(make_case(
                    requirement,
                    f"{field.title()} at {label} ({number:g})",
                    TestCaseType.BOUNDARY if valid else TestCaseType.NEGATIVE,
                    [f"Enter {number:g} as the {field} value.", "Submit the value."],
                    {field: number},
                    f"The application {'accepts' if valid else 'rejects'} {number:g}" + ("." if valid else " with a validation error."),
                ))
    return cases


def _first_field(requirement: Requirement) -> str:
    return requirement.input_fields[0].name if requirement.input_fields else "input"


def _string_of_length(length: int) -> str:
    return ("A" * length) if length else ""


def _unique(points: list[tuple]) -> list[tuple]:
    result = []
    seen: set[tuple] = set()
    for point in points:
        if point not in seen:
            seen.add(point)
            result.append(point)
    return result


def _length_bounds(operator: str, value: object) -> tuple[int | None, int | None] | None:
    if operator == "length_range" and isinstance(value, str) and "-" in value:
        low, high = value.split("-", 1)
        return int(low), int(high)
    if isinstance(value, int):
        if operator == "length_min":
            return value, None
        if operator == "length_max":
            return None, value
        if operator == "length_exact":
            return value, value
    return None


def _numeric_bounds(operator: str, value: object) -> tuple[float, float] | None:
    if operator == "range_inclusive" and isinstance(value, str) and "-" in value:
        low, high = value.split("-", 1)
        return float(low), float(high)
    if isinstance(value, (int, float)):
        if operator in {"minimum", "greater_than"}:
            return float(value), float(value) + 100
        if operator in {"maximum", "less_than"}:
            return float(value) - 100, float(value)
    return None


def _numeric_points(operator: str, value: object, low: float, high: float) -> list[tuple[float, bool, str]]:
    if operator == "range_inclusive":
        return [(low - 1, False, "below minimum"), (low, True, "minimum"), (low + 1, True, "above minimum"),
                (high - 1, True, "below maximum"), (high, True, "maximum"), (high + 1, False, "above maximum")]
    boundary = float(value)
    if operator in {"minimum", "greater_than"}:
        return [(boundary - 1, False, "below minimum"), (boundary, operator == "minimum", "minimum"),
                (boundary + 1, True, "above minimum")]
    return [(boundary - 1, True, "below maximum"), (boundary, operator == "maximum", "maximum"),
            (boundary + 1, False, "above maximum")]
