"""Validate raw or modeled test cases against the canonical schema and requirements."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from pydantic import ValidationError

from app.models import Requirement, TestCase

_PLACEHOLDER = re.compile(
    r"\b(?:xxx+|tbd|todo|n/?a|not applicable|to be determined|placeholder|lorem ipsum|same as above)\b",
    re.I,
)


def validate_test_cases(
    raw_items: Iterable[TestCase | dict[str, Any]],
    requirements: Iterable[Requirement] | None = None,
) -> tuple[list[TestCase], list[dict[str, Any]]]:
    """Validate cases and return (valid, rejected), retaining original rejected data.

    Passing parsed requirements enforces Requirement_ID traceability. If omitted, only
    schema and expected-result placeholder checks run.
    """
    requirement_ids = {item.requirement_id for item in requirements} if requirements is not None else None
    valid: list[TestCase] = []
    rejected: list[dict[str, Any]] = []
    for item in raw_items:
        original = item.model_dump(mode="json") if isinstance(item, TestCase) else item
        try:
            case = item if isinstance(item, TestCase) else TestCase.model_validate(item)
            reasons: list[str] = []
            if requirement_ids is not None and case.requirement_id not in requirement_ids:
                reasons.append(f"Requirement_ID '{case.requirement_id}' does not exist in the parsed requirements.")
            if _PLACEHOLDER.search(case.expected_result):
                reasons.append("Expected Result contains placeholder text and must be made specific.")
            if reasons:
                rejected.append(_rejection(original, " ".join(reasons)))
            else:
                valid.append(case)
        except ValidationError as exc:
            details = []
            for error in exc.errors(include_url=False):
                location = ".".join(str(part) for part in error["loc"]) or "item"
                details.append(f"{location}: {error['msg']}")
            rejected.append(_rejection(original, "; ".join(details)))
        except (TypeError, ValueError) as exc:
            rejected.append(_rejection(original, str(exc)))
    return valid, rejected


def test_data_key_warnings(case: TestCase, requirement: Requirement) -> list[str]:
    """Report test data keys unrelated to the declared inputs; never reject the case."""
    if not case.test_data:
        return []
    field_names = {field.name.casefold().replace(" ", "_") for field in requirement.input_fields}
    if not field_names:
        return [f"{case.tc_id}: test data keys {', '.join(case.test_data)} cannot be matched because {requirement.requirement_id} declares no input fields."]

    unrelated = []
    for key in case.test_data:
        normalized = key.casefold().replace(" ", "_")
        base = re.sub(r"_(?:length|whitespace_only|surrounding_spaces)$", "", normalized)
        if base.startswith("condition_"):
            continue
        if not any(field == base or field in base or base in field for field in field_names):
            unrelated.append(key)
    if unrelated:
        return [f"{case.tc_id}: test data key(s) {', '.join(unrelated)} do not match declared inputs for {requirement.requirement_id}."]
    return []


def _rejection(original: Any, reason: str) -> dict[str, Any]:
    if isinstance(original, dict):
        result = dict(original)
    elif isinstance(original, (str, int, float, bool)) or original is None:
        result = {"original": original}
    else:
        result = {"original": repr(original)}
    result["rejection_reason"] = reason
    return result
