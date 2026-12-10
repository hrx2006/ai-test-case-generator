"""Generation orchestrator: combine algorithms, skip flagged requirements, and assign IDs."""

from __future__ import annotations

from collections.abc import Iterable

from app.models import Requirement, TestCase
from tcgen.generation.boundary import generate_boundary_cases
from tcgen.generation.decision_table import generate_decision_table_cases
from tcgen.generation.equivalence import generate_equivalence_cases
from tcgen.generation.templates import generate_template_cases


def generate_for_requirement(requirement: Requirement) -> list[TestCase]:
    """Generate cases for one requirement; vague requirements intentionally yield none."""
    if requirement.needs_review:
        return []
    generated = (
        generate_boundary_cases(requirement)
        + generate_equivalence_cases(requirement)
        + generate_decision_table_cases(requirement)
        + generate_template_cases(requirement)
    )
    unique_cases = _deduplicate(generated)
    return [case.model_copy(update={"tc_id": f"TC_{index:03d}"}) for index, case in enumerate(unique_cases, start=1)]


def generate_all(requirements: Iterable[Requirement]) -> list[TestCase]:
    """Generate all cases and assign stable sequential IDs in requirement order."""
    result: list[TestCase] = []
    seen: set[tuple[str, tuple[str, ...], tuple[tuple[str, str], ...]]] = set()
    for requirement in requirements:
        for case in generate_for_requirement(requirement):
            signature = (
                case.requirement_id,
                tuple(case.steps),
                tuple(sorted((key, repr(value)) for key, value in case.test_data.items())),
            )
            if signature in seen:
                continue
            seen.add(signature)
            result.append(case.model_copy(update={"tc_id": f"TC_{len(result) + 1:03d}"}))
    return result


def _deduplicate(cases: list[TestCase]) -> list[TestCase]:
    result: list[TestCase] = []
    seen: set[tuple[str, tuple[str, ...], tuple[tuple[str, str], ...]]] = set()
    for case in cases:
        signature = (
            case.requirement_id,
            tuple(case.steps),
            tuple(sorted((key, repr(value)) for key, value in case.test_data.items())),
        )
        if signature not in seen:
            seen.add(signature)
            result.append(case)
    return result
