"""Write JSON, CSV, and Excel exports under one collision-safe timestamped stem."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from app.models import Requirement, ValidationResult
from tcgen.export.csv_export import export_csv
from tcgen.export.excel_export import export_excel
from tcgen.export.json_export import export_json


def export_all(
    result: ValidationResult,
    output_dir: str | Path,
    base_name: str,
    flagged_requirements: list[Requirement] | None = None,
) -> dict[str, Path]:
    """Export all formats; always add a UTC timestamp and avoid existing paths."""
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    clean_base = Path(base_name).name
    clean_base = Path(clean_base).stem or "test-cases"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    stem = f"{clean_base}_{stamp}"
    suffix = 1
    while any((directory / f"{stem}.{extension}").exists() for extension in ("json", "csv", "xlsx")):
        stem = f"{clean_base}_{stamp}_{suffix}"
        suffix += 1

    paths = {
        "json": directory / f"{stem}.json",
        "csv": directory / f"{stem}.csv",
        "xlsx": directory / f"{stem}.xlsx",
    }
    export_json(result, paths["json"], flagged_requirements)
    export_csv(result.valid_cases, paths["csv"])
    export_excel(result, paths["xlsx"], flagged_requirements)
    return paths
