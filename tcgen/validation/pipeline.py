"""End-to-end validation pipeline with final IDs assigned after deduplication."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from app.models import Requirement, TestCase, ValidationResult
from tcgen.validation.coverage import compute_coverage
from tcgen.validation.dedupe import deduplicate_cases
from tcgen.validation.schema_check import test_data_key_warnings, validate_test_cases
from tcgen.validation.traceability import (
    build_traceability_matrix,
    build_traceability_rows,
    find_orphan_test_cases,
)


def run_validation(requirements: Iterable[Requirement], test_cases: Iterable[TestCase | dict[str, Any]]) -> ValidationResult:
    """Validate cases, deduplicate, renumber, and report traceability and coverage."""
    requirements = list(requirements)
    raw_cases = list(test_cases)
    valid_cases, rejected_cases = validate_test_cases(raw_cases, requirements)
    warnings: list[str] = []
    requirements_by_id = {requirement.requirement_id: requirement for requirement in requirements}
    for case in valid_cases:
        requirement = requirements_by_id.get(case.requirement_id)
        if requirement:
            warnings.extend(test_data_key_warnings(case, requirement))

    kept, removed = deduplicate_cases(valid_cases, warning_sink=warnings)
    final_cases = [case.model_copy(update={"tc_id": f"TC_{index:03d}"}) for index, case in enumerate(kept, start=1)]
    for case in find_orphan_test_cases(requirements, final_cases):
        warnings.append(f"Orphan test case {case.tc_id} references unknown requirement {case.requirement_id}.")
    matrix = build_traceability_matrix(requirements, final_cases)
    return ValidationResult(
        valid_cases=final_cases,
        rejected_cases=rejected_cases,
        removed_duplicates=removed,
        traceability_rows=build_traceability_rows(requirements, matrix),
        coverage_report=compute_coverage(requirements, final_cases),
        warnings=list(dict.fromkeys(warnings)),
    )
