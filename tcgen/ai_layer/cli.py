"""Compare algorithmic generation with one configured AI backend."""

from __future__ import annotations

import argparse
from pathlib import Path

from app.config import Settings, get_settings
from tcgen.pipeline import run_pipeline


def main() -> None:
    parser = argparse.ArgumentParser(description="Run test generation with AI enhancement on or off.")
    parser.add_argument("document", type=Path, help="TXT or PDF requirements document")
    parser.add_argument("--backend", choices=("ollama", "gemini", "openai_compatible", "off"), default=None)
    args = parser.parse_args()

    settings = get_settings()
    if args.backend:
        values = settings.model_dump()
        values.update({"ai_backend": args.backend, "ai_provider": args.backend, "ai_enabled": args.backend != "off", "ai_config_warning": None})
        settings = Settings(**values)
    output = run_pipeline(args.document, use_ai=args.backend != "off" if args.backend else None, settings=settings)
    print(f"Backend used: {output.ai_stats['backend_used']}")
    print(f"Algorithm-only cases: {sum(case.source.value == 'algorithm' for case in output.result.valid_cases)}")
    print(f"AI-added cases: {output.ai_stats['cases_added']}")
    print(f"Final cases: {len(output.result.valid_cases)}")
    print(f"Calls made: {output.ai_stats['calls_made']}; failures: {output.ai_stats['failures']}")
    if output.result.warnings:
        print("Warnings:")
        for warning in output.result.warnings:
            print(f"- {warning}")
    else:
        print("Warnings: none")


if __name__ == "__main__":
    main()
