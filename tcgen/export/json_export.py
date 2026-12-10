"""Full JSON report export."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.models import Requirement, ValidationResult


def export_json(
    result: ValidationResult,
    path: str | Path,
    flagged_requirements: list[Requirement] | None = None,
    ai_stats: dict[str, int | str] | None = None,
) -> Path:
    """Write cases, coverage, traceability, review flags, warnings, and audit records."""
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    flagged = flagged_requirements if flagged_requirements is not None else _flagged_from_rows(result)
    payload: dict[str, Any] = {
        "test_cases": [case.model_dump(mode="json") for case in result.valid_cases],
        "coverage_report": result.coverage_report.model_dump(mode="json"),
        "traceability_rows": result.traceability_rows,
        "flagged_requirements": [requirement.model_dump(mode="json") for requirement in flagged],
        "warnings": result.warnings,
        "ai_stats": ai_stats or {"backend_used": "off", "calls_made": 0, "cases_added": 0, "failures": 0},
        "removed_duplicates": result.removed_duplicates,
        "rejected_cases": result.rejected_cases,
    }
    output_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return output_path


def _flagged_from_rows(result: ValidationResult) -> list[dict[str, str | None]]:
    """Best-effort flagged output when callers have only the validation result."""
    return [
        {
            "requirement_id": str(row.get("Requirement_ID", "")),
            "raw_text": str(row.get("Requirement Text", "")),
            "review_reason": None,
        }
        for row in result.traceability_rows
        if row.get("Status") == "flagged for review"
    ]
