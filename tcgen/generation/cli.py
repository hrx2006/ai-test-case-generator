"""CLI: parse a requirements document and display generated cases and counts."""

from __future__ import annotations

import argparse
from collections import Counter
from pathlib import Path
from textwrap import wrap

from tcgen.generation.engine import generate_all
from tcgen.ingestion import clean_text, load_document, split_requirements
from tcgen.parsing import parse_requirement


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate algorithmic test cases from requirements.")
    parser.add_argument("document", type=Path, help="Path to a .txt or .pdf requirements document")
    args = parser.parse_args()
    text = clean_text(load_document(args.document))
    requirements = [parse_requirement(req_id, statement) for req_id, statement in split_requirements(text)]
    cases = generate_all(requirements)

    if cases:
        headers = ("TC_ID", "Requirement", "Type", "Priority", "Title", "Expected Result")
        rows = [(case.tc_id, case.requirement_id, case.type.value, case.priority.value, case.title, case.expected_result) for case in cases]
        widths = [11, 12, 12, 10, 34, 52]
        print(" | ".join(header.ljust(widths[i]) for i, header in enumerate(headers)))
        print("-+-".join("-" * width for width in widths))
        for row in rows:
            cells = [wrap(str(value), width=widths[i], break_long_words=True) or [""] for i, value in enumerate(row)]
            for line_index in range(max(len(cell) for cell in cells)):
                print(" | ".join(
                    (cells[column][line_index] if line_index < len(cells[column]) else "").ljust(widths[column])
                    for column in range(len(widths))
                ))
    else:
        print("No test cases generated.")

    type_counts = Counter(case.type.value for case in cases)
    priority_counts = Counter(case.priority.value for case in cases)
    flagged = [req.requirement_id for req in requirements if req.needs_review]
    print(f"\nSummary: {len(cases)} test cases from {len(requirements)} requirements")
    print("By type: " + (", ".join(f"{key}={value}" for key, value in sorted(type_counts.items())) or "none"))
    print("By priority: " + (", ".join(f"{key}={value}" for key, value in sorted(priority_counts.items())) or "none"))
    print("Requirements flagged for review: " + (", ".join(flagged) if flagged else "none"))


if __name__ == "__main__":
    main()
