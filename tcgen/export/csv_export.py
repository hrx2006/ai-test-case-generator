"""CSV export using the exact shared columns and Excel-friendly UTF-8 BOM."""

from __future__ import annotations

import csv
from pathlib import Path
from collections.abc import Iterable

from app.models import TestCase
from tcgen.export.schema import EXPORT_COLUMNS, to_export_row


def export_csv(test_cases: Iterable[TestCase], path: str | Path) -> Path:
    """Write a UTF-8-with-BOM CSV with headers exactly matching EXPORT_COLUMNS."""
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=EXPORT_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for test_case in test_cases:
            writer.writerow(to_export_row(test_case))
    return output_path
