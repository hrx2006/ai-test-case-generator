"""Stage 4 tests for schema checks, dedupe, traceability, coverage, and pipeline."""

from pathlib import Path

import pytest

from app.models import Priority, Requirement, TestCase as CaseModel, TestCaseType as CaseType, TestSource as Source
from app.models.requirement import Constraint, InputField
from tcgen.generation import generate_all
from tcgen.generation.boundary import generate_boundary_cases
from tcgen.ingestion import clean_text, load_document, split_requirements
from tcgen.parsing import parse_requirement
from tcgen.validation.coverage import compute_coverage
from tcgen.validation.dedupe import deduplicate_cases
from tcgen.validation.pipeline import run_validation
from tcgen.validation.schema_check import validate_test_cases
from tcgen.validation.traceability import (
    build_traceability_matrix,
    build_traceability_rows,
    find_orphan_test_cases,
)


def req(req_id: str, *, review: bool = False, fields: list[str] | None = None) -> Requirement:
    return Requirement(
        requirement_id=req_id,
        raw_text=f"The system shall validate {req_id}.",
        needs_review=review,
        review_reason="Needs a measurable acceptance criterion." if review else None,
        input_fields=[InputField(name=name) for name in (fields or [])],
    )


def case(
    req_id: str = "FR-1",
    *,
    tc_id: str = "TC_X",
    title: str = "Accept valid email input",
    steps: list[str] | None = None,
    test_data: dict | None = None,
    expected: str = "The application accepts the valid email and opens the account.",
    source: Source = Source.ALGORITHM,
    priority: Priority = Priority.MEDIUM,
) -> CaseModel:
    return CaseModel(
        tc_id=tc_id,
        requirement_id=req_id,
        title=title,
        type=CaseType.FUNCTIONAL,
        preconditions=[],
        steps=steps or ["1. Enter user@example.test", "2. Submit the form"],
        test_data=test_data or {"email": "user@example.test"},
        expected_result=expected,
        source=source,
        priority=priority,
    )


def test_schema_check_keeps_valid_and_rejects_bad_items_with_original_data() -> None:
    requirements = [req("FR-1", fields=["email"])]
    good = case().model_dump(mode="json")
    missing_step = {**good, "tc_id": "TC_BAD", "steps": []}
    bad_enum = {**good, "tc_id": "TC_ENUM", "type": "random"}
    blank_title = {**good, "tc_id": "TC_TITLE", "title": " "}
    placeholder = {**good, "tc_id": "TC_TBD", "expected_result": "TBD"}
    unknown_req = {**good, "tc_id": "TC_ORPHAN", "requirement_id": "FR-404"}

    valid, rejected = validate_test_cases([case(), good, missing_step, bad_enum, blank_title, placeholder, unknown_req], requirements)

    assert len(valid) == 2
    assert len(rejected) == 5
    by_id = {item.get("tc_id"): item for item in rejected}
    assert "steps" in by_id["TC_BAD"]["rejection_reason"]
    assert "type" in by_id["TC_ENUM"]["rejection_reason"]
    assert "title" in by_id["TC_TITLE"]["rejection_reason"]
    assert by_id["TC_TBD"]["expected_result"] == "TBD"
    assert "placeholder" in by_id["TC_TBD"]["rejection_reason"].lower()
    assert "FR-404" in by_id["TC_ORPHAN"]["rejection_reason"]


def test_data_key_mismatch_warns_without_rejecting() -> None:
    requirements = [req("FR-1", fields=["email"])]
    item = case(test_data={"mystery": "value"})

    valid, rejected = validate_test_cases([item], requirements)

    assert len(valid) == 1
    assert rejected == []


def test_exact_duplicate_removed_and_algorithm_case_preferred(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("tcgen.validation.dedupe._load_model", lambda: None)
    ai = case(tc_id="TC_AI", source=Source.AI, priority=Priority.HIGH)
    algorithm = case(tc_id="TC_ALG", source=Source.ALGORITHM, priority=Priority.LOW)

    kept, removed = deduplicate_cases([ai, algorithm])

    assert [item.tc_id for item in kept] == ["TC_ALG"]
    assert removed[0]["removed_tc_id"] == "TC_AI"
    assert "exact duplicate" in removed[0]["reason"].lower()


class _MockEmbeddingModel:
    def encode(self, texts: list[str], normalize_embeddings: bool = True) -> list[list[float]]:
        return [[0.0, 1.0] if "other requirement" in text.lower() else [1.0, 0.0] for text in texts]


def test_semantic_near_duplicates_removed_only_within_requirement(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("tcgen.validation.dedupe._load_model", lambda: _MockEmbeddingModel())
    first = case(title="Accept a valid email address")
    near = case(
        title="Allow a correctly formatted email address",
        steps=["1. Provide a valid email", "2. Send the form"],
        test_data={"email": "second@example.test"},
        expected="The valid email is accepted and the account is opened.",
        priority=Priority.HIGH,
    )
    other_requirement = case(
        req_id="FR-2",
        title="Other requirement: accept valid email",
        steps=["1. Provide a valid email", "2. Send the form"],
        test_data={"email": "third@example.test"},
    )

    kept, removed = deduplicate_cases([first, near, other_requirement], threshold=0.90)

    assert len(kept) == 2
    assert {item.requirement_id for item in kept} == {"FR-1", "FR-2"}
    assert len(removed) == 1
    assert "semantic duplicate" in removed[0]["reason"].lower()
    assert removed[0]["duplicate_of_tc_id"] == near.tc_id


def test_semantic_dedupe_preserves_distinct_boundary_values(monkeypatch: pytest.MonkeyPatch) -> None:
    class SameEmbeddingModel:
        def encode(self, texts: list[str], normalize_embeddings: bool = True) -> list[list[float]]:
            return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr("tcgen.validation.dedupe._load_model", lambda: SameEmbeddingModel())
    boundary_requirement = Requirement(
        requirement_id="FR-AMOUNT",
        raw_text="Amount must be from 1 to 10000.",
        input_fields=[InputField(name="amount")],
        constraints=[Constraint(subject="amount", operator="range_inclusive", value="1-10000", description="from 1 to 10000")],
    )

    generated = generate_boundary_cases(boundary_requirement)
    kept, removed = deduplicate_cases(generated, threshold=0.90)

    assert [case.test_data["amount"] for case in kept] == [0, 1, 2, 9999, 10000, 10001]
    assert removed == []


def test_embedding_failure_falls_back_to_exact_dedupe(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_load():
        raise OSError("offline model cache is empty")

    monkeypatch.setattr("tcgen.validation.dedupe._load_model", fail_load)
    warnings: list[str] = []
    kept, removed = deduplicate_cases([case(tc_id="TC_1"), case(tc_id="TC_2")], warning_sink=warnings)

    assert len(kept) == 1
    assert len(removed) == 1
    assert any("exact deduplication only" in item.lower() for item in warnings)


def test_traceability_matrix_rows_and_orphans() -> None:
    requirements = [req("FR-1"), req("FR-2", review=True)]
    cases = [case("FR-1", tc_id="TC_001"), case("FR-404", tc_id="TC_ORPHAN")]

    matrix = build_traceability_matrix(requirements, cases)
    rows = build_traceability_rows(requirements, matrix)
    orphans = find_orphan_test_cases(requirements, cases)

    assert matrix == {"FR-1": ["TC_001"], "FR-2": []}
    assert rows[0]["Status"] == "covered"
    assert rows[1]["Status"] == "flagged for review"
    assert rows[0]["TC_IDs"] == "TC_001"
    assert [item.tc_id for item in orphans] == ["TC_ORPHAN"]


def test_coverage_normal_case_excludes_flagged_from_denominator() -> None:
    requirements = [req("FR-1"), req("FR-2"), req("FR-3", review=True)]
    report = compute_coverage(requirements, [case("FR-1"), case("FR-1", tc_id="TC_2")])

    assert report.total_requirements == 3
    assert report.covered_requirements == 1
    assert report.flagged_for_review == 1
    assert report.uncovered_requirement_ids == ["FR-2"]
    assert report.coverage_percent == 50.0


def test_coverage_all_flagged_and_zero_requirements_are_safe() -> None:
    all_flagged = compute_coverage([req("FR-1", review=True)], [])
    none = compute_coverage([], [])

    assert all_flagged.coverage_percent == 100.0
    assert all_flagged.uncovered_requirement_ids == []
    assert none.coverage_percent == 100.0
    assert none.total_requirements == 0


def test_one_uncovered_requirement_has_zero_coverage() -> None:
    report = compute_coverage([req("FR-1")], [])

    assert report.coverage_percent == 0.0
    assert report.uncovered_requirement_ids == ["FR-1"]


def test_pipeline_renumbers_after_dedupe_without_gaps(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("tcgen.validation.dedupe._load_model", lambda: None)
    requirements = [req("FR-1", fields=["email"])]
    first = case(tc_id="OLD_001")
    duplicate = case(tc_id="OLD_003")
    separate = case(tc_id="OLD_004", title="Reject a malformed email", test_data={"email": "bad"}, expected="The application rejects the email with a validation error.")

    result = run_validation(requirements, [first, duplicate, separate])

    assert [item.tc_id for item in result.valid_cases] == ["TC_001", "TC_002"]
    assert len(result.removed_duplicates) == 1
    assert result.traceability_rows[0]["TC_IDs"] == "TC_001, TC_002"


def test_end_to_end_pipeline_on_sample_login(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("tcgen.validation.dedupe._load_model", lambda: None)
    sample_path = Path("data/samples/sample_login.txt")
    text = clean_text(load_document(sample_path))
    requirements = [parse_requirement(req_id, body) for req_id, body in split_requirements(text)]
    generated = generate_all(requirements)

    result = run_validation(requirements, generated)

    assert result.coverage_report.total_requirements == 4
    assert result.coverage_report.flagged_requirement_ids == ["FR-3", "FR-4"]
    assert result.coverage_report.coverage_percent == 100.0
    assert result.rejected_cases == []
    assert [case.tc_id for case in result.valid_cases] == [f"TC_{index:03d}" for index in range(1, len(result.valid_cases) + 1)]
