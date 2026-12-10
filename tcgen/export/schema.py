"""Stable flat export schema derived from the canonical TestCase Pydantic model."""

from __future__ import annotations

import json

from app.models import TestCase

EXPORT_COLUMNS: tuple[str, ...] = (
    "TC_ID",
    "Requirement_ID",
    "Title",
    "Type",
    "Preconditions",
    "Steps",
    "Test Data",
    "Expected Result",
    "Priority",
    "Source",
)


def to_export_row(test_case: TestCase) -> dict[str, str]:
    """Convert one test case to the agreed, spreadsheet-friendly column layout."""
    return {
        "TC_ID": test_case.tc_id,
        "Requirement_ID": test_case.requirement_id,
        "Title": test_case.title,
        "Type": test_case.type.value,
        "Preconditions": "\n".join(test_case.preconditions),
        "Steps": "\n".join(test_case.steps),
        "Test Data": json.dumps(test_case.test_data, ensure_ascii=False, sort_keys=True),
        "Expected Result": test_case.expected_result,
        "Priority": test_case.priority.value,
        "Source": test_case.source.value,
    }
