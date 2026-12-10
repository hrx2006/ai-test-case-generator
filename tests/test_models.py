"""Stage 1 checks for the requirement and test case contracts."""

import pytest
from pydantic import ValidationError

from app.config.settings import Settings
from app.models import Requirement, TestCase as CaseModel, TestCaseType as CaseType


def test_valid_test_case_accepts_schema_values() -> None:
    case = CaseModel.model_validate(
        {
            "tc_id": "TC-0001",
            "requirement_id": "FR-001",
            "title": "Accept a valid sign in",
            "type": "functional",
            "steps": ["Enter valid credentials", "Submit the form"],
            "expected_result": "The user is signed in.",
        }
    )

    assert case.type is CaseType.FUNCTIONAL
    assert case.priority.value == "Medium"
    assert case.source.value == "algorithm"


def test_test_case_rejects_empty_steps() -> None:
    with pytest.raises(ValidationError):
        CaseModel.model_validate(
            {
                "tc_id": "TC-0001",
                "requirement_id": "FR-001",
                "title": "Invalid case",
                "type": "functional",
                "steps": [],
                "expected_result": "Something happens.",
            }
        )


def test_requirement_can_be_flagged_for_review() -> None:
    requirement = Requirement.model_validate(
        {
            "requirement_id": "REQ-001",
            "raw_text": "The system should respond quickly.",
            "needs_review": True,
            "review_reason": "The response time limit is unspecified.",
        }
    )

    assert requirement.needs_review is True
    assert requirement.review_reason is not None


def test_ai_disabled_forces_provider_off() -> None:
    settings = Settings(ai_provider="ollama", ai_enabled=False)

    assert settings.ai_provider == "off"


def test_gemini_requires_key_when_enabled() -> None:
    with pytest.raises(ValidationError, match="GEMINI_API_KEY"):
        Settings(ai_provider="gemini", ai_enabled=True)
