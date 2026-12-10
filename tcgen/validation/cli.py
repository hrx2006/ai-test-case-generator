"""CLI to parse, generate, validate, and summarize a requirements document."""

from __future__ import annotations

import argparse
from pathlib import Path

from tcgen.generation import generate_all
from tcgen.ingestion import clean_text, load_document, split_requirements
from tcgen.parsing import parse_requirement
from tcgen.validation.pipeline import run_validation


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Stage 4 validation on a requirements document.")
    parser.add_argument("document", type=Path, help="Path to a .txt or .pdf requirements document")
    args = parser.parse_args()
    text = clean_text(load_document(args.document))
    requirements = [parse_requirement(req_id, body) for req_id, body in split_requirements(text)]
    result = run_validation(requirements, generate_all(requirements))
    report = result.coverage_report

    print("Coverage summary")
    print(f"  Requirements: {report.total_requirements}; covered: {report.covered_requirements}; flagged: {report.flagged_for_review}")
    print(f"  Test cases: {report.total_test_cases}; coverage: {report.coverage_percent:.2f}%")
    print(f"  Uncovered: {', '.join(report.uncovered_requirement_ids) or 'none'}")
    print(f"  Weak coverage (one case): {', '.join(report.weak_coverage_requirement_ids) or 'none'}")

    print(f"\nRemoved duplicates: {len(result.removed_duplicates)}")
    for item in result.removed_duplicates:
        print(f"  {item['removed_tc_id']} -> {item['duplicate_of_tc_id']}: {item['reason']}")
    print(f"\nRejected items: {len(result.rejected_cases)}")
    for item in result.rejected_cases:
        print(f"  {item.get('tc_id', '(no ID)')}: {item['rejection_reason']}")

    print("\nTraceability")
    print("Requirement_ID | Status               | Count | TC_IDs")
    print("---------------+----------------------+-------+------------------------------")
    for row in result.traceability_rows:
        print(f"{row['Requirement_ID']:<14} | {row['Status']:<20} | {row['Count']:<5} | {row['TC_IDs']}")
    print("\nWarnings")
    for warning in result.warnings:
        print(f"  - {warning}")
    if not result.warnings:
        print("  none")


if __name__ == "__main__":
    main()
