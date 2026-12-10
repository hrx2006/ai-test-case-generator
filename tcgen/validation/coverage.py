"""Compute requirement coverage, case counts, and weak coverage markers."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

from app.models import CoverageReport, Requirement, TestCase
from tcgen.validation.traceability import build_traceability_matrix


def compute_coverage(requirements: Iterable[Requirement], test_cases: Iterable[TestCase]) -> CoverageReport:
    """Compute coverage for non-flagged requirements; zero eligible requirements means 100%."""
    requirements = list(requirements)
    test_cases = list(test_cases)
    matrix = build_traceability_matrix(requirements, test_cases)
    flagged = [requirement for requirement in requirements if requirement.needs_review]
    eligible = [requirement for requirement in requirements if not requirement.needs_review]
    covered = [requirement for requirement in eligible if matrix[requirement.requirement_id]]
    uncovered = [requirement.requirement_id for requirement in eligible if not matrix[requirement.requirement_id]]
    coverage_percent = len(covered) / len(eligible) * 100.0 if eligible else 100.0
    weak = [requirement.requirement_id for requirement in covered if len(matrix[requirement.requirement_id]) == 1]
    return CoverageReport(
        total_requirements=len(requirements),
        covered_requirements=len(covered),
        flagged_for_review=len(flagged),
        total_test_cases=len(test_cases),
        coverage_percent=round(coverage_percent, 2),
        uncovered_requirement_ids=uncovered,
        flagged_requirement_ids=[requirement.requirement_id for requirement in flagged],
        test_cases_by_type=dict(Counter(case.type.value for case in test_cases)),
        test_cases_by_priority=dict(Counter(case.priority.value for case in test_cases)),
        weak_coverage_requirement_ids=weak,
    )
