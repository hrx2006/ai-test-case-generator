"""Phase 3 deterministic metric, dataset, persistence, and API tests."""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.models import Priority, TestCase as CaseModel, TestCaseType as CaseType, TestSource as CaseSource
from tcgen.api import auth
from tcgen.api.main import app, settings
from tcgen.evaluation.dataset import ExpectedCase, EvaluationDataset, EvaluationRequirement, load_dataset
from tcgen.evaluation.engine import evaluate_cases


def _dataset(expected_cases: list[ExpectedCase]) -> EvaluationDataset:
    return EvaluationDataset(
        name="Test dataset", version="test", methodology="Written and reviewed by a human.",
        requirements=[EvaluationRequirement(id="REQ-1", domain="test", category="functional", text="The system must accept email.")],
        expected_cases=expected_cases,
    )


def _case(*, title: str = "Accept email", case_type: CaseType = CaseType.FUNCTIONAL, tc_id: str = "TC-1") -> CaseModel:
    return CaseModel(
        tc_id=tc_id, requirement_id="REQ-1", title=title, type=case_type,
        preconditions=["The form is open"], steps=["Enter a valid email", "Submit the form"],
        test_data={"email": "user@example.test"}, expected_result="The email is accepted.",
        priority=Priority.MEDIUM, source=CaseSource.ALGORITHM,
    )


def _expected(*, title: str = "Accept a valid email", category: str = "positive") -> ExpectedCase:
    return ExpectedCase(
        id="GT-1", requirement_id="REQ-1", title=title, preconditions=["The form is open"],
        steps=["Provide a valid email", "Submit"], expected_result="The system accepts the email.", category=category,
    )


def test_dataset_loads_with_domains_and_human_methodology() -> None:
    dataset = load_dataset()
    assert len(dataset.requirements) == 12
    assert len(dataset.expected_cases) == 14
    assert {item.domain for item in dataset.requirements} >= {"banking", "e-commerce", "authentication", "healthcare", "booking"}
    assert "manually" in dataset.methodology.casefold()


def test_matching_accepts_different_wording_and_calculates_metrics() -> None:
    result = evaluate_cases(_dataset([_expected()]), [_case()])
    assert result.true_positives[0].expected_id == "GT-1"
    assert result.precision == 1.0
    assert result.recall == 1.0
    assert result.f1_score == 1.0
    assert result.requirement_coverage == 1.0


def test_partial_missing_extra_duplicate_and_category_metrics() -> None:
    expected = [_expected(), _expected(title="Reject invalid email", category="negative").model_copy(update={"id": "GT-2"})]
    generated = [_case(), _case(tc_id="TC-2"), _case(title="Unrelated extra", tc_id="TC-3")]
    result = evaluate_cases(_dataset(expected), generated)
    assert len(result.true_positives) == 1
    assert len(result.false_negatives) == 1
    assert len(result.false_positives) == 2
    assert result.duplicate_rate > 0
    assert result.category_coverage["positive"] == 1.0
    assert result.category_coverage["negative"] == 0.0


def test_zero_generated_and_empty_expected_are_safe() -> None:
    result = evaluate_cases(_dataset([_expected()]), [])
    assert result.precision == result.recall == result.f1_score == 0.0
    assert len(result.false_negatives) == 1
    empty = evaluate_cases(_dataset([]), [])
    assert empty.precision == empty.recall == empty.f1_score == 0.0
    assert empty.requirement_coverage == 0.0


def test_invalid_expected_reference_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown requirements"):
        EvaluationDataset(
            name="Invalid", version="1", methodology="Human",
            requirements=[EvaluationRequirement(id="REQ-1", domain="test", category="functional", text="A requirement")],
            expected_cases=[_expected().model_copy(update={"requirement_id": "REQ-404"})],
        )


@pytest.fixture
def evaluation_db(tmp_path, monkeypatch):
    path = tmp_path / "evaluation.sqlite3"
    monkeypatch.setattr(settings, "auth_db_path", str(path))
    monkeypatch.setattr(auth, "PASSWORD_ITERATIONS", 1_000)
    return path


def _client(prefix: str) -> TestClient:
    client = TestClient(app)
    response = client.post("/auth/register", json={"email": f"{prefix}-{uuid4().hex}@example.test", "display_name": prefix, "password": "strong-test-password"})
    assert response.status_code == 201
    return client


def test_evaluation_api_authentication_and_persistence(evaluation_db) -> None:
    with TestClient(app) as anonymous:
        assert anonymous.get("/evaluation/datasets").status_code == 401
        assert anonymous.post("/evaluation/run", json={}).status_code == 401
    with _client("eval-owner") as client:
        datasets = client.get("/evaluation/datasets")
        assert datasets.status_code == 200
        assert datasets.json()["datasets"][0]["expected_cases"] == 14
        run = client.post("/evaluation/run", json={"dataset": "phase3_v1"})
        assert run.status_code == 200
        payload = run.json()
        assert payload["id"] >= 1
        assert payload["generated_case_count"] >= 0
        history = client.get("/evaluation/results")
        assert history.status_code == 200
        assert history.json()["results"][0]["id"] == payload["id"]
        assert client.get("/evaluation/summary").json()["latest"]["id"] == payload["id"]


def test_evaluation_history_isolated_between_users(evaluation_db) -> None:
    with _client("eval-alice") as alice, _client("eval-bob") as bob:
        assert alice.post("/evaluation/run", json={"dataset": "phase3_v1"}).status_code == 200
        assert len(alice.get("/evaluation/results").json()["results"]) == 1
        assert bob.get("/evaluation/results").json()["results"] == []
