"""Deterministic precision/recall evaluation with explainable case matching."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.models import TestCase
from tcgen.evaluation.dataset import ExpectedCase, EvaluationDataset
from tcgen.validation.dedupe import _exact_key

_STOPWORDS = {"the", "a", "an", "and", "or", "to", "of", "is", "are", "must", "system", "case"}
_POSITIVE = {"accept", "allow", "complete", "store", "save", "success", "meets", "accepted"}
_NEGATIVE = {"reject", "deny", "error", "invalid", "blank", "expired", "unavailable", "outside", "fail", "locked"}


class MatchRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_id: str
    generated_id: str | None = None
    score: float = 0.0
    reason: str = ""


class EvaluationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_name: str
    dataset_version: str
    requirement_count: int
    expected_case_count: int
    generated_case_count: int
    true_positives: list[MatchRecord]
    false_positives: list[dict[str, Any]]
    false_negatives: list[dict[str, Any]]
    precision: float
    recall: float
    f1_score: float
    requirement_coverage: float
    duplicate_rate: float
    category_coverage: dict[str, float]
    missing_scenarios: list[dict[str, Any]]
    redundant_scenarios: list[dict[str, Any]]


def evaluate_cases(dataset: EvaluationDataset, generated_cases: list[TestCase]) -> EvaluationResult:
    expected = list(dataset.expected_cases)
    available = list(generated_cases)
    matches: list[MatchRecord] = []
    used: set[int] = set()
    for expected_case in expected:
        candidates = [
            (index, _match_score(expected_case, candidate))
            for index, candidate in enumerate(available)
            if index not in used and candidate.requirement_id == expected_case.requirement_id
        ]
        if not candidates:
            continue
        index, (score_value, reason) = max(candidates, key=lambda item: item[1][0])
        if score_value >= 0.35:
            used.add(index)
            matches.append(MatchRecord(expected_id=expected_case.id, generated_id=available[index].tc_id, score=score_value, reason=reason))

    matched_expected = {item.expected_id for item in matches}
    matched_generated = {item.generated_id for item in matches}
    false_negatives = [item.model_dump(mode="json") for item in expected if item.id not in matched_expected]
    false_positives = [item.model_dump(mode="json") for item in available if item.tc_id not in matched_generated]
    duplicate_rate, redundant = _duplicate_metrics(available)
    category_coverage = {}
    for category in ("positive", "negative", "boundary", "edge"):
        category_expected = [item for item in expected if item.category == category]
        category_matched = [item for item in matches if next((case.category for case in expected if case.id == item.expected_id), None) == category]
        category_coverage[category] = _ratio(len(category_matched), len(category_expected))
    covered_requirements = {item.generated_id and next((case.requirement_id for case in available if case.tc_id == item.generated_id), None) for item in matches}
    requirement_coverage = _ratio(len(covered_requirements - {None}), len(dataset.requirements))
    precision = _ratio(len(matches), len(available))
    recall = _ratio(len(matches), len(expected))
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    missing = [{"requirement_id": item.requirement_id, "expected_case_id": item.id, "title": item.title, "category": item.category} for item in expected if item.id not in matched_expected]
    return EvaluationResult(
        dataset_name=dataset.name, dataset_version=dataset.version,
        requirement_count=len(dataset.requirements), expected_case_count=len(expected), generated_case_count=len(available),
        true_positives=matches, false_positives=false_positives, false_negatives=false_negatives,
        precision=round(precision, 4), recall=round(recall, 4), f1_score=round(f1, 4),
        requirement_coverage=round(requirement_coverage, 4), duplicate_rate=round(duplicate_rate, 4),
        category_coverage={key: round(value, 4) for key, value in category_coverage.items()},
        missing_scenarios=missing, redundant_scenarios=redundant,
    )


def _match_score(expected: ExpectedCase, generated: TestCase) -> tuple[float, str]:
    expected_tokens = _tokens(" ".join([expected.title, *expected.steps, expected.expected_result]))
    generated_tokens = _tokens(" ".join([generated.title, *generated.steps, generated.expected_result]))
    overlap = len(expected_tokens & generated_tokens) / max(1, len(expected_tokens | generated_tokens))
    category = "positive" if generated.type.value == "functional" else generated.type.value
    category_bonus = 0.25 if category == expected.category else 0.0
    polarity_bonus = 0.15 if bool(expected_tokens & _NEGATIVE) == bool(generated_tokens & _NEGATIVE) else 0.0
    return min(1.0, overlap + category_bonus + polarity_bonus), f"requirement ID; token overlap={overlap:.3f}; category={'matched' if category == expected.category else 'different'}"


def _tokens(value: str) -> set[str]:
    return {token for token in re.findall(r"[a-z0-9]+", value.casefold()) if token not in _STOPWORDS and len(token) > 2}


def _ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def _duplicate_metrics(cases: list[TestCase]) -> tuple[float, list[dict[str, Any]]]:
    counts = Counter(_exact_key(case) for case in cases)
    duplicate_count = sum(count - 1 for count in counts.values() if count > 1)
    redundant = [{"tc_id": case.tc_id, "reason": "Exact duplicate of another generated case."} for index, case in enumerate(cases) if _exact_key(case) in counts and any(_exact_key(other) == _exact_key(case) for other in cases[:index])]
    return _ratio(duplicate_count, len(cases)), redundant
