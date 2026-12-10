"""Requirement-level AI enhancement with JSON extraction and schema validation."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable
from typing import Any

from app.config import Settings
from app.models import Requirement, TestCase, TestSource
from tcgen.ai_layer.base import LLMBackend
from tcgen.ai_layer.prompts import build_enhancement_prompt
from tcgen.validation.schema_check import validate_test_cases

logger = logging.getLogger(__name__)


def enhance(requirement: Requirement, existing_cases: list[TestCase], backend: LLMBackend,
            settings: Settings, warning_sink: list[str] | None = None) -> list[TestCase]:
    """Request only missing cases; never alters or removes the algorithm baseline."""
    warnings = warning_sink if warning_sink is not None else []
    if requirement.needs_review:
        return []
    validation_feedback: str | None = None
    retained: list[TestCase] = []
    total_attempts = settings.ai_max_retries + 1
    for attempt in range(total_attempts):
        prompt = build_enhancement_prompt(requirement, existing_cases + retained, validation_feedback)
        try:
            response = backend.generate(prompt)
        except Exception as exc:
            _warn(warnings, f"AI enhancement failed for {requirement.requirement_id} ({backend.name}): {exc}")
            return retained
        try:
            decoded = _parse_json_array(response)
        except (ValueError, json.JSONDecodeError) as exc:
            validation_feedback = f"Malformed JSON response: {exc}"
            if attempt + 1 < total_attempts:
                continue
            _warn(warnings, f"AI returned malformed JSON for {requirement.requirement_id} after {total_attempts} attempt(s).")
            return retained

        prepared, preparation_errors = _prepare_items(decoded, requirement)
        valid, rejected = validate_test_cases(prepared, [requirement])
        errors = preparation_errors + [item.get("rejection_reason", "Invalid TestCase") for item in rejected]
        retained.extend(valid)
        retained = _dedupe_ai_items(retained)
        if not errors:
            return retained
        validation_feedback = "; ".join(str(error) for error in errors)
        if attempt + 1 >= total_attempts:
            _warn(warnings, f"Some AI cases for {requirement.requirement_id} were rejected after {total_attempts} attempt(s): {validation_feedback}")
            return retained
    return retained


def enhance_all(requirements: Iterable[Requirement], cases: list[TestCase], backend: LLMBackend | None,
                settings: Settings) -> tuple[list[TestCase], dict[str, int | str], list[str]]:
    """Enhance each eligible requirement once per request and return aggregate statistics."""
    requirements = list(requirements)
    cases = list(cases)
    stats: dict[str, int | str] = {"backend_used": backend.name if backend else "off", "calls_made": 0, "cases_added": 0, "failures": 0}
    warnings: list[str] = []
    if backend is None:
        return cases, stats, warnings
    by_requirement: dict[str, list[TestCase]] = {}
    for case in cases:
        by_requirement.setdefault(case.requirement_id, []).append(case)
    additions: list[TestCase] = []
    for requirement in requirements:
        if requirement.needs_review:
            continue
        stats["calls_made"] = int(stats["calls_made"]) + 1
        warning_count = len(warnings)
        additions.extend(enhance(requirement, by_requirement.get(requirement.requirement_id, []), backend, settings, warnings))
        if len(warnings) > warning_count:
            stats["failures"] = int(stats["failures"]) + 1
    stats["cases_added"] = len(additions)
    return cases + additions, stats, warnings


def _parse_json_array(response: str) -> list[Any]:
    """Extract the first balanced JSON array from plain text or fenced output."""
    if not isinstance(response, str) or not response.strip():
        raise ValueError("response was empty")
    text = re.sub(r"```(?:json)?\s*", "", response, flags=re.I).replace("```", "")
    start = text.find("[")
    if start < 0:
        raise ValueError("no JSON array was found")
    depth, in_string, escaped = 0, False, False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                decoded = json.loads(text[start:index + 1])
                if not isinstance(decoded, list):
                    raise ValueError("top-level JSON value must be an array")
                return decoded
    raise ValueError("JSON array was incomplete")


def _prepare_items(items: list[Any], requirement: Requirement) -> tuple[list[dict[str, Any]], list[str]]:
    prepared: list[dict[str, Any]] = []
    errors: list[str] = []
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            errors.append(f"array item {index} must be a JSON object")
            continue
        target = item.get("requirement_id")
        if target != requirement.requirement_id:
            errors.append(f"array item {index} targets Requirement_ID {target!r}, expected {requirement.requirement_id!r}")
            continue
        candidate = dict(item)
        candidate["tc_id"] = f"AI_TMP_{index:03d}"
        candidate["source"] = TestSource.AI.value
        prepared.append(candidate)
    return prepared, errors


def _dedupe_ai_items(cases: list[TestCase]) -> list[TestCase]:
    seen: set[tuple[str, tuple[str, ...], str]] = set()
    result = []
    for case in cases:
        data = json.dumps(case.test_data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        key = case.requirement_id, tuple(case.steps), data
        if key not in seen:
            seen.add(key)
            result.append(case)
    return result


def _warn(warnings: list[str], message: str) -> None:
    warnings.append(message)
    logger.warning(message)
