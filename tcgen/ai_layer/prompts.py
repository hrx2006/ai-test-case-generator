"""Editable prompt templates for requirement-level test enhancement."""

from __future__ import annotations

import json

from app.models import Requirement, TestCase

ENHANCEMENT_PROMPT = """You improve software test cases for exactly one requirement.

REQUIREMENT ID: {requirement_id}
ORIGINAL REQUIREMENT:
{requirement_text}

EXTRACTED CONSTRAINTS:
{constraints_json}

EXISTING ALGORITHM-GENERATED CASES (do not repeat them):
{existing_cases_json}

Task:
- Add only scenarios missing from the existing cases.
- Use realistic, clearly synthetic test data.
- Make steps clear, ordered, and numbered as strings.
- Make expected results specific and observable, including validation/error behavior where justified.
- Do not invent features, behavior, limits, or constraints absent from the requirement.
- Every returned item must target Requirement_ID {requirement_id}.

Strict output rules:
- Return ONLY a JSON array of objects matching the TestCase fields, excluding tc_id.
- Each object must contain requirement_id, title, type, preconditions, steps, test_data,
  expected_result, priority, and source. Use source "ai".
- type must be one of: functional, negative, boundary, edge.
- priority must be one of: High, Medium, Low.
- Use arrays for preconditions and steps and an object for test_data.
- No markdown fences, no prose, no explanation outside the JSON array.
"""

RETRY_FEEDBACK = """
Your previous response had validation problems:
{validation_error}
Return a corrected JSON array only. Keep valid requirement facts and do not add unsupported behavior.
"""


def build_enhancement_prompt(requirement: Requirement, existing_cases: list[TestCase], validation_error: str | None = None) -> str:
    """Build one compact prompt for a requirement and its existing algorithm cases."""
    constraints = [constraint.model_dump(mode="json") for constraint in requirement.constraints]
    cases = [case.model_dump(mode="json") for case in existing_cases]
    prompt = ENHANCEMENT_PROMPT.format(
        requirement_id=requirement.requirement_id,
        requirement_text=requirement.raw_text,
        constraints_json=json.dumps(constraints, ensure_ascii=False, separators=(",", ":")),
        existing_cases_json=json.dumps(cases, ensure_ascii=False, separators=(",", ":")),
    )
    if validation_error:
        prompt += RETRY_FEEDBACK.format(validation_error=validation_error)
    return prompt
