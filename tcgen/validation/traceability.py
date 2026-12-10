"""Build requirement-to-test links, orphan checks, and export-friendly rows."""

from __future__ import annotations

from collections.abc import Iterable

from app.models import Requirement, TestCase


def build_traceability_matrix(requirements: Iterable[Requirement], test_cases: Iterable[TestCase]) -> dict[str, list[str]]:
    """Map every requirement ID to its test IDs, including uncovered requirements."""
    matrix = {requirement.requirement_id: [] for requirement in requirements}
    for case in test_cases:
        if case.requirement_id in matrix:
            matrix[case.requirement_id].append(case.tc_id)
    return matrix


def find_orphan_test_cases(requirements: Iterable[Requirement], test_cases: Iterable[TestCase]) -> list[TestCase]:
    """Return cases whose Requirement_ID is absent from the parsed document."""
    requirement_ids = {requirement.requirement_id for requirement in requirements}
    return [case for case in test_cases if case.requirement_id not in requirement_ids]


def build_traceability_rows(requirements: Iterable[Requirement], matrix: dict[str, list[str]]) -> list[dict[str, object]]:
    """Build flat rows suitable for CSV or Excel export."""
    rows = []
    for requirement in requirements:
        tc_ids = matrix.get(requirement.requirement_id, [])
        status = "flagged for review" if requirement.needs_review else ("covered" if tc_ids else "uncovered")
        rows.append({
            "Requirement_ID": requirement.requirement_id,
            "Requirement Text": requirement.raw_text,
            "Status": status,
            "TC_IDs": ", ".join(tc_ids),
            "Count": len(tc_ids),
        })
    return rows
