"""Tests for CSV, JSON, and multi-sheet Excel exports."""

import csv
import json
from pathlib import Path

from openpyxl import load_workbook

from app.models import Requirement
from app.models.requirement import InputField
from tcgen.export import EXPORT_COLUMNS, export_csv, export_excel, export_json
from tcgen.export.export_all import export_all
from tcgen.validation.pipeline import run_validation


def make_result(monkeypatch, with_case: bool = True):
    monkeypatch.setattr("tcgen.validation.dedupe._load_model", lambda: None)
    if not with_case:
        return run_validation([], []), []
    requirement = Requirement(
        requirement_id="FR-1",
        raw_text="The system must accept a valid email address.",
        input_fields=[InputField(name="email")],
    )
    flagged = Requirement(
        requirement_id="FR-2",
        raw_text="The system should be user-friendly.",
        needs_review=True,
        review_reason="User-friendly is not measurable.",
    )
    test_case = {
        "tc_id": "TC_001",
        "requirement_id": "FR-1",
        "title": "Accept a valid email",
        "type": "functional",
        "preconditions": ["Application is available"],
        "steps": ["1. Enter a valid email", "2. Submit"],
        "test_data": {"email": "person@example.test"},
        "expected_result": "The email is accepted and the account form proceeds.",
        "priority": "High",
        "source": "algorithm",
    }
    from app.models import TestCase

    result = run_validation([requirement, flagged], [TestCase.model_validate(test_case)])
    return result, [flagged]


def test_json_csv_and_excel_exports_have_expected_content(tmp_path: Path, monkeypatch) -> None:
    result, flagged = make_result(monkeypatch)
    json_path = export_json(result, tmp_path / "cases.json", flagged)
    csv_path = export_csv(result.valid_cases, tmp_path / "cases.csv")
    excel_path = export_excel(result, tmp_path / "cases.xlsx", flagged)

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert set(payload) >= {"test_cases", "coverage_report", "traceability_rows", "flagged_requirements", "warnings"}
    assert payload["flagged_requirements"][0]["requirement_id"] == "FR-2"

    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        assert tuple(reader.fieldnames or ()) == EXPORT_COLUMNS
        rows = list(reader)
    assert rows[0]["TC_ID"] == "TC_001"

    workbook = load_workbook(excel_path, data_only=False)
    assert workbook.sheetnames == ["Test Cases", "Traceability", "Coverage Summary", "Needs Review", "Removed - Rejected"]
    assert tuple(cell.value for cell in workbook["Test Cases"][1]) == EXPORT_COLUMNS
    assert [cell.value for cell in workbook["Traceability"][1]] == ["Requirement_ID", "Requirement Text", "Status", "TC_IDs", "Count"]
    assert workbook["Test Cases"].freeze_panes == "A2"
    assert workbook["Test Cases"].auto_filter.ref
    assert workbook["Test Cases"]["A1"].font.name == "Arial"
    assert workbook["Test Cases"]["I2"].fill.fgColor.rgb.endswith("F4CCCC")
    assert workbook["Coverage Summary"]["B3"].value.startswith("=COUNTIF(")
    assert workbook["Needs Review"]["C2"].value == "User-friendly is not measurable."


def test_empty_result_exports_without_crashing(tmp_path: Path, monkeypatch) -> None:
    result, flagged = make_result(monkeypatch, with_case=False)

    assert export_json(result, tmp_path / "empty.json", flagged).is_file()
    assert export_csv(result.valid_cases, tmp_path / "empty.csv").is_file()
    assert export_excel(result, tmp_path / "empty.xlsx", flagged).is_file()


def test_export_all_uses_timestamped_non_overwriting_names(tmp_path: Path, monkeypatch) -> None:
    result, flagged = make_result(monkeypatch)

    first = export_all(result, tmp_path / "new-output", "demo", flagged)
    second = export_all(result, tmp_path / "new-output", "demo", flagged)

    assert set(first) == {"json", "csv", "xlsx"}
    assert all(path.is_file() for path in first.values())
    assert all(path.is_file() for path in second.values())
    assert all(first[key] != second[key] for key in first)
    assert all("demo_" in path.stem for path in first.values())
