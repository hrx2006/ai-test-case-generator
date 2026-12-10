"""Command line entry point for parsing a TXT or PDF requirements document."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from tcgen.ingestion import clean_text, load_document, split_requirements
from tcgen.parsing import parse_requirement


def main() -> None:
    parser = argparse.ArgumentParser(description="Parse requirement statements from a TXT or PDF document.")
    parser.add_argument("document", type=Path, help="Path to a .txt or .pdf requirements document")
    args = parser.parse_args()
    text = clean_text(load_document(args.document))
    parsed = [parse_requirement(req_id, statement).model_dump(mode="json")
              for req_id, statement in split_requirements(text)]
    print(json.dumps(parsed, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
