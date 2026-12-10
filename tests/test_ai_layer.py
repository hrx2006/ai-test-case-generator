"""AI enhancement tests use deterministic fake backends; no real network calls are made."""

import json
from pathlib import Path

import pytest

from app.config import Settings
from app.models import Priority, Requirement, TestCase as CaseModel, TestCaseType as CaseType, TestSource as Source
from app.models.requirement import Constraint
from tcgen.ai_layer.enhancer import enhance, enhance_all
from tcgen.ai_layer.factory import get_backend
from tcgen.pipeline import run_pipeline
from tcgen.validation.pipeline import run_validation


def valid_ai_case(requirement_id: str = "FR-1") -> dict:
    return {
        "requirement_id": requirement_id,
        "title": "Reject a malformed email address",
        "type": "negative",
        "preconditions": ["The registration form is open"],
        "steps": ["1. Enter not-an-email in the email field", "2. Submit the form"],
        "test_data": {"email": "not-an-email"},
        "expected_result": "The form remains open and an email format validation message is displayed.",
        "priority": "High",
        "source": "ai",
    }


class FakeBackend:
    name = "fake"

    def __init__(self, responses: list[str] | None = None, error: Exception | None = None) -> None:
        self.responses = list(responses or [])
        self.error = error
        self.prompts: list[str] = []

    def generate(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        if not self.responses:
            return "[]"
        return self.responses.pop(0)


def make_requirement(*, review: bool = False) -> Requirement:
    return Requirement(
        requirement_id="FR-1",
        raw_text="The system shall accept a valid email address.",
        input_fields=[],
        constraints=[Constraint(subject="email", operator="format", value="email", description="valid email format")],
        needs_review=review,
        review_reason="Needs measurable criteria." if review else None,
    )


def test_valid_json_adds_ai_source_cases() -> None:
    backend = FakeBackend([json.dumps([valid_ai_case()])])

    cases = enhance(make_requirement(), [], backend, Settings(ai_max_retries=0))

    assert len(cases) == 1
    assert cases[0].source is Source.AI
    assert cases[0].requirement_id == "FR-1"
    assert "EXTRACTED CONSTRAINTS" in backend.prompts[0]


@pytest.mark.parametrize(
    "response",
    [
        "```json\n" + json.dumps([valid_ai_case()]) + "\n```",
        "Here are additional cases:\n" + json.dumps([valid_ai_case()]) + "\nEnd of response.",
    ],
)
def test_json_array_is_extracted_from_fences_or_extra_text(response: str) -> None:
    cases = enhance(make_requirement(), [], FakeBackend([response]), Settings(ai_max_retries=0))

    assert len(cases) == 1
    assert cases[0].source is Source.AI


def test_malformed_json_retries_then_fails_gracefully() -> None:
    backend = FakeBackend(["not json", "still not json"])
    warnings: list[str] = []

    cases = enhance(make_requirement(), [], backend, Settings(ai_max_retries=1), warnings)

    assert cases == []
    assert len(backend.prompts) == 2
    assert "Malformed JSON" in backend.prompts[1]
    assert any("malformed JSON" in warning for warning in warnings)


def test_schema_invalid_items_are_rejected_while_valid_siblings_are_kept() -> None:
    invalid = {**valid_ai_case(), "title": ""}
    backend = FakeBackend([json.dumps([valid_ai_case(), invalid])])
    warnings: list[str] = []

    cases = enhance(make_requirement(), [], backend, Settings(ai_max_retries=0), warnings)

    assert len(cases) == 1
    assert cases[0].source is Source.AI
    assert any("title" in warning for warning in warnings)


def test_wrong_requirement_id_is_rejected() -> None:
    warnings: list[str] = []
    cases = enhance(
        make_requirement(), [], FakeBackend([json.dumps([valid_ai_case("FR-OTHER")])]),
        Settings(ai_max_retries=0), warnings,
    )

    assert cases == []
    assert any("FR-OTHER" in warning for warning in warnings)


def test_backend_exception_does_not_affect_algorithm_cases() -> None:
    requirement = make_requirement()
    algorithm_case = CaseModel(
        tc_id="TC_001", requirement_id="FR-1", title="Algorithm baseline",
        type=CaseType.FUNCTIONAL, steps=["1. Submit a valid address"],
        test_data={"email": "valid@example.test"}, expected_result="The address is accepted.",
        source=Source.ALGORITHM,
    )
    warnings: list[str] = []

    cases, stats, warnings = enhance_all(
        [requirement], [algorithm_case], FakeBackend(error=TimeoutError("request timed out")),
        Settings(ai_max_retries=1),
    )

    assert cases == [algorithm_case]
    assert stats == {"backend_used": "fake", "calls_made": 1, "cases_added": 0, "failures": 1}
    assert any("timed out" in warning for warning in warnings)


def test_backend_off_returns_no_backend_and_no_ai_calls() -> None:
    settings = Settings(ai_backend="off", ai_enabled=False)

    assert get_backend(settings) is None


def test_missing_gemini_key_falls_back_with_warning(caplog: pytest.LogCaptureFixture) -> None:
    settings = Settings(ai_backend="gemini", gemini_api_key=None)

    assert settings.ai_backend == "off"
    assert settings.ai_config_warning
    assert get_backend(settings) is None
    assert "GEMINI_API_KEY is missing" in caplog.text


def test_needs_review_requirement_is_never_sent_to_backend() -> None:
    backend = FakeBackend([json.dumps([valid_ai_case()])])
    warnings: list[str] = []

    cases = enhance(make_requirement(review=True), [], backend, Settings(), warnings)

    assert cases == []
    assert backend.prompts == []
    assert warnings == []


def test_algorithm_case_wins_when_ai_returns_an_exact_duplicate(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("tcgen.validation.dedupe._load_model", lambda: None)
    shared = {
        "requirement_id": "FR-1",
        "title": "Reject a malformed email address",
        "type": "negative",
        "preconditions": ["The registration form is open"],
        "steps": ["1. Enter not-an-email in the email field", "2. Submit the form"],
        "test_data": {"email": "not-an-email"},
        "expected_result": "The form remains open and an email format validation message is displayed.",
        "priority": "Low",
    }
    algorithm = CaseModel(tc_id="TC_ALG", source=Source.ALGORITHM, **shared)
    ai = CaseModel(tc_id="TC_AI", source=Source.AI, **shared)

    result = run_validation([make_requirement()], [ai, algorithm])

    assert len(result.valid_cases) == 1
    assert result.valid_cases[0].source is Source.ALGORITHM
    assert result.removed_duplicates[0]["removed_tc_id"] == "TC_AI"


def test_ai_backend_off_pipeline_matches_algorithm_only(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("tcgen.validation.dedupe._load_model", lambda: None)
    path = tmp_path / "req.txt"
    path.write_text("FR-1: The system must accept an email in valid email format.", encoding="utf-8")
    settings = Settings(ai_backend="off", ai_enabled=False)

    forced_off = run_pipeline(path, use_ai=False, settings=settings)
    configured_off = run_pipeline(path, use_ai=None, settings=settings)

    assert [case.model_dump(mode="json") for case in forced_off.result.valid_cases] == [
        case.model_dump(mode="json") for case in configured_off.result.valid_cases
    ]
    assert configured_off.ai_stats == {"backend_used": "off", "calls_made": 0, "cases_added": 0, "failures": 0}


def test_pipeline_backend_timeout_keeps_algorithm_cases(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("tcgen.validation.dedupe._load_model", lambda: None)
    monkeypatch.setattr("tcgen.pipeline.get_backend", lambda settings: FakeBackend(error=TimeoutError("offline")))
    path = tmp_path / "req.txt"
    path.write_text("FR-1: The system must accept an email in valid email format.", encoding="utf-8")
    settings = Settings(ai_backend="ollama", ai_enabled=True)

    algorithm = run_pipeline(path, use_ai=False, settings=settings)
    enhanced = run_pipeline(path, use_ai=None, settings=settings)

    assert [case.model_dump(mode="json") for case in enhanced.result.valid_cases] == [
        case.model_dump(mode="json") for case in algorithm.result.valid_cases
    ]
    assert enhanced.ai_stats["failures"] == 1
    assert any("offline" in warning for warning in enhanced.result.warnings)


def test_gemini_and_ollama_rest_calls_use_configured_timeouts(monkeypatch: pytest.MonkeyPatch) -> None:
    from tcgen.ai_layer.gemini_backend import GeminiBackend
    from tcgen.ai_layer.ollama_backend import OllamaBackend

    class Response:
        def __init__(self, payload: dict) -> None:
            self.payload = payload

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return self.payload

    requests_seen = []

    def mock_post(url: str, **kwargs):
        requests_seen.append((url, kwargs))
        if "generateContent" in url:
            return Response({"candidates": [{"content": {"parts": [{"text": "[]"}]}}]})
        return Response({"response": "[]"})

    monkeypatch.setattr("tcgen.ai_layer.gemini_backend.requests.post", mock_post)
    monkeypatch.setattr("tcgen.ai_layer.ollama_backend.requests.post", mock_post)
    gemini_settings = Settings(ai_backend="gemini", gemini_api_key="from-env", ai_timeout_seconds=12)
    ollama_settings = Settings(ai_backend="ollama", ollama_url="http://localhost:11434", ai_timeout_seconds=13)

    assert GeminiBackend(gemini_settings).generate("prompt") == "[]"
    assert OllamaBackend(ollama_settings).generate("prompt") == "[]"
    assert requests_seen[0][1]["timeout"] == (5, 12)
    assert requests_seen[1][0].endswith("/api/generate")
    assert requests_seen[1][1]["json"]["stream"] is False
    assert requests_seen[1][1]["timeout"] == (5, 13)


def test_openai_compatible_backend_uses_configured_endpoint_key_model_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    from tcgen.ai_layer.openai_compatible_backend import OpenAICompatibleBackend

    class Response:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"choices": [{"message": {"content": "[{}]"}}]}

    seen = {}

    def mock_post(url: str, **kwargs):
        seen.update(url=url, **kwargs)
        return Response()

    monkeypatch.setattr("tcgen.ai_layer.openai_compatible_backend.requests.post", mock_post)
    settings = Settings(
        ai_backend="openai_compatible",
        openai_compatible_api_key="test-key-from-env",
        openai_compatible_base_url="https://llm.example.test/v1/",
        openai_compatible_model="test-chat-model",
        ai_timeout_seconds=17,
    )

    backend = OpenAICompatibleBackend(settings)

    assert backend.name == "openai_compatible"
    assert get_backend(settings).name == "openai_compatible"
    assert backend.generate("prompt") == "[{}]"
    assert seen["url"] == "https://llm.example.test/v1/chat/completions"
    assert seen["headers"]["Authorization"] == "Bearer test-key-from-env"
    assert seen["json"]["model"] == "test-chat-model"
    assert seen["json"]["stream"] is False
    assert seen["timeout"] == (5, 17)


def test_openai_compatible_backend_without_key_falls_back_with_warning(caplog: pytest.LogCaptureFixture) -> None:
    settings = Settings(ai_backend="openai_compatible", openai_compatible_api_key=None)

    assert settings.ai_backend == "off"
    assert settings.ai_config_warning
    assert get_backend(settings) is None
    assert "OPENAI_COMPATIBLE_API_KEY is missing" in caplog.text
