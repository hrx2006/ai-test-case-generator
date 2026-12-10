"""Styled multi-sheet Excel workbook export."""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.models import Priority, Requirement, ValidationResult
from tcgen.export.schema import EXPORT_COLUMNS, to_export_row

_HEADER_FILL = PatternFill("solid", fgColor="1F4E78")
_PRIORITY_FILLS = {
    "High": PatternFill("solid", fgColor="F4CCCC"),
    "Medium": PatternFill("solid", fgColor="FFF2CC"),
    "Low": PatternFill("solid", fgColor="D9EAD3"),
}


def export_excel(
    result: ValidationResult,
    path: str | Path,
    flagged_requirements: list[Requirement] | None = None,
) -> Path:
    """Write a formatted workbook containing test, traceability, coverage, and audit sheets."""
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    flagged = flagged_requirements if flagged_requirements is not None else []
    workbook = Workbook()
    cases_sheet = workbook.active
    cases_sheet.title = "Test Cases"
    _write_test_cases(cases_sheet, result)
    _write_traceability(workbook.create_sheet("Traceability"), result)
    _write_coverage(workbook.create_sheet("Coverage Summary"), result)
    _write_review(workbook.create_sheet("Needs Review"), flagged, result)
    # Excel forbids '/' in worksheet titles, so use the equivalent valid title.
    _write_audit(workbook.create_sheet("Removed - Rejected"), result)
    _style_all(workbook)
    workbook.save(output_path)
    return output_path


def _write_test_cases(sheet, result: ValidationResult) -> None:
    sheet.append(list(EXPORT_COLUMNS))
    for case in result.valid_cases:
        row = to_export_row(case)
        sheet.append([row[column] for column in EXPORT_COLUMNS])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    widths = [14, 18, 36, 16, 34, 48, 38, 52, 13, 14]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    priority_column = EXPORT_COLUMNS.index("Priority") + 1
    for row_index in range(2, sheet.max_row + 1):
        cell = sheet.cell(row=row_index, column=priority_column)
        cell.fill = _PRIORITY_FILLS.get(str(cell.value), PatternFill(fill_type=None))


def _write_traceability(sheet, result: ValidationResult) -> None:
    columns = ("Requirement_ID", "Requirement Text", "Status", "TC_IDs", "Count")
    sheet.append(list(columns))
    for row in result.traceability_rows:
        sheet.append([row.get(column, "") for column in columns])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for letter, width in {"A": 18, "B": 72, "C": 24, "D": 48, "E": 12}.items():
        sheet.column_dimensions[letter].width = width


def _write_coverage(sheet, result: ValidationResult) -> None:
    sheet.append(["Metric", "Value"])
    rows = result.traceability_rows
    test_count = len(result.valid_cases)
    last_trace_row = max(2, len(rows) + 1)
    last_case_row = max(2, test_count + 1)
    metrics = [
        ("Total Requirements", f"=COUNTA('Traceability'!A2:A{last_trace_row})"),
        ("Covered Requirements", f'=COUNTIF(\'Traceability\'!C2:C{last_trace_row},"covered")'),
        ("Flagged for Review", f'=COUNTIF(\'Traceability\'!C2:C{last_trace_row},"flagged for review")'),
        ("Eligible Requirements", "=B2-B4"),
        ("Total Test Cases", f"=COUNTA('Test Cases'!A2:A{last_case_row})"),
        ("Coverage Percentage", "=IF(B5=0,100,B3/B5*100)"),
    ]
    for row in metrics:
        sheet.append(list(row))
    sheet["B7"].number_format = '0.00"%"'
    sheet.append([])
    sheet.append(["Test Cases by Type", "Count"])
    for case_type in ("functional", "negative", "boundary", "edge"):
        sheet.append([case_type, f'=COUNTIF(\'Test Cases\'!D:D,"{case_type}")'])
    sheet.append([])
    sheet.append(["Test Cases by Priority", "Count"])
    priority_column = get_column_letter(EXPORT_COLUMNS.index("Priority") + 1)
    for priority in (Priority.HIGH.value, Priority.MEDIUM.value, Priority.LOW.value):
        sheet.append([priority, f'=COUNTIF(\'Test Cases\'!{priority_column}:{priority_column},"{priority}")'])
    sheet.append([])
    sheet.append(["Weak Coverage Requirements (one case)"])
    weak = result.coverage_report.weak_coverage_requirement_ids
    for requirement_id in weak or ["None"]:
        sheet.append([requirement_id])
    sheet.append([])
    sheet.append(["Uncovered Requirements"])
    uncovered = result.coverage_report.uncovered_requirement_ids
    for requirement_id in uncovered or ["None"]:
        sheet.append([requirement_id])
    sheet.column_dimensions["A"].width = 44
    sheet.column_dimensions["B"].width = 24


def _write_review(sheet, requirements: list[Requirement], result: ValidationResult) -> None:
    sheet.append(["Requirement_ID", "Requirement Text", "Review Reason"])
    for requirement in requirements:
        sheet.append([requirement.requirement_id, requirement.raw_text, requirement.review_reason or "Needs review; no specific reason recorded."])
    if not requirements:
        for row in result.traceability_rows:
            if row.get("Status") == "flagged for review":
                sheet.append([row.get("Requirement_ID"), row.get("Requirement Text"), "Needs review; reason was not supplied to exporter."])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for letter, width in {"A": 18, "B": 72, "C": 72}.items():
        sheet.column_dimensions[letter].width = width


def _write_audit(sheet, result: ValidationResult) -> None:
    sheet.append(["Record Type", "TC_ID", "Related TC_ID", "Requirement_ID", "Title / Data", "Reason"])
    for item in result.removed_duplicates:
        case = item.get("case", {})
        sheet.append(["Duplicate removed", item.get("removed_tc_id"), item.get("duplicate_of_tc_id"),
                      case.get("requirement_id"), case.get("title"), item.get("reason")])
    for item in result.rejected_cases:
        tc_id = item.get("tc_id", "")
        requirement_id = item.get("requirement_id", "")
        title = item.get("title", "")
        sheet.append(["Rejected", tc_id, "", requirement_id, title, item.get("rejection_reason", "Unknown validation error")])
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for letter, width in {"A": 20, "B": 16, "C": 18, "D": 18, "E": 42, "F": 72}.items():
        sheet.column_dimensions[letter].width = width


def _style_all(workbook: Workbook) -> None:
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                cell.font = Font(name="Arial", size=10, bold=cell.row == 1)
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                if cell.row == 1:
                    cell.fill = _HEADER_FILL
                    cell.font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
