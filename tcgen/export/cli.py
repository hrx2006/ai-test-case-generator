"""CLI for exporting all supported formats from a requirements document."""

from __future__ import annotations

import argparse
from pathlib import Path

from tcgen.export.export_all import export_all
from tcgen.pipeline import run_pipeline


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate and export test cases from requirements.")
    parser.add_argument("document", type=Path, help="TXT or PDF requirements document")
    parser.add_argument("--out", type=Path, default=Path("output"), help="Output directory")
    parser.add_argument("--base-name", help="Base filename (defaults to document name)")
    args = parser.parse_args()
    result, flagged = run_pipeline(args.document)
    paths = export_all(result, args.out, args.base_name or args.document.stem, flagged)
    for file_type, path in paths.items():
        print(f"{file_type}: {path}")


if __name__ == "__main__":
    main()
