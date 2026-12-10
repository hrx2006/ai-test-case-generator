"""Shared parse -> generate -> enhance -> validate pipeline for API, CLI, and UI."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

from app.config import Settings, get_settings
from app.models import Requirement, ValidationResult
from tcgen.ai_layer.enhancer import enhance_all
from tcgen.ai_layer.factory import get_backend
from tcgen.generation import generate_all
from tcgen.ingestion import ExtractionResult, clean_text, extract_document, split_requirements
from tcgen.parsing import parse_requirement
from tcgen.validation.pipeline import run_validation


@dataclass
class PipelineOutput:
    """Run result plus the AI stats needed by API/UI callers.

    Iteration preserves Stage 5's ``result, flagged = run_pipeline(...)`` usage.
    """

    result: ValidationResult
    flagged_requirements: list[Requirement]
    ai_stats: dict[str, int | str]
    requirements: list[Requirement] = field(default_factory=list)
    extraction: dict[str, object] = field(default_factory=dict)

    def __iter__(self) -> Iterator[object]:
        yield self.result
        yield self.flagged_requirements


def run_pipeline(
    path: str | Path,
    use_ai: bool | None = None,
    *,
    settings: Settings | None = None,
) -> PipelineOutput:
    """Run ingestion, parsing, algorithm generation, optional AI, and validation.

    ``None`` follows configured AI_BACKEND. True requests the configured backend;
    False forces the Stage 5 algorithm-only path.
    """
    settings = settings or get_settings()
    extraction: ExtractionResult = extract_document(path)
    source = clean_text(extraction.text)
    requirements = [parse_requirement(req_id, body) for req_id, body in split_requirements(source)]
    pipeline_warnings: list[str] = list(extraction.warnings)
    if not requirements:
        pipeline_warnings.append("No requirements were identified in the extracted document.")
    algorithm_cases = generate_all(requirements)

    should_use_ai = settings.ai_backend != "off" if use_ai is None else use_ai
    if settings.ai_config_warning:
        pipeline_warnings.append(settings.ai_config_warning)
    stats: dict[str, int | str] = {
        "backend_used": "off",
        "calls_made": 0,
        "cases_added": 0,
        "failures": 0,
    }
    cases = algorithm_cases
    if should_use_ai:
        backend = get_backend(settings)
        if backend is None:
            if settings.ai_backend == "off":
                pipeline_warnings.append("AI was requested but AI_BACKEND is off; algorithm-only generation was used.")
            else:
                pipeline_warnings.append("Configured AI backend is unavailable; algorithm-only generation was used.")
        cases, stats, ai_warnings = enhance_all(requirements, algorithm_cases, backend, settings)
        pipeline_warnings.extend(ai_warnings)

    result = run_validation(requirements, cases)
    # Report additions that survived the shared validation and dedupe pass.
    stats["cases_added"] = sum(case.source.value == "ai" for case in result.valid_cases)
    if pipeline_warnings:
        result = result.model_copy(update={"warnings": list(dict.fromkeys(result.warnings + pipeline_warnings))})
    flagged = [requirement for requirement in requirements if requirement.needs_review]
    return PipelineOutput(
        result=result,
        flagged_requirements=flagged,
        ai_stats=stats,
        requirements=requirements,
        extraction=extraction.as_dict(),
    )
