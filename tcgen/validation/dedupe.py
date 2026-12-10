"""Exact and optional semantic deduplication scoped to a single requirement."""

from __future__ import annotations

import json
import logging
import math
import re
from functools import lru_cache
from typing import Any

from app.config import get_settings
from app.models import Priority, TestCase, TestSource

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _load_model():
    """Load the semantic model once; cache unavailable status for offline runs."""
    try:
        from sentence_transformers import SentenceTransformer

        # Never block a CLI run on model downloads: use the local cache when present.
        # Developers who want semantic dedupe can pre-cache this model once; offline
        # or first-run environments immediately fall back to exact deduplication.
        return SentenceTransformer("all-MiniLM-L6-v2", local_files_only=True)
    except Exception as exc:
        logger.warning("Semantic deduplication model unavailable; using exact deduplication only: %s", exc)
        return None


def deduplicate_cases(
    cases: list[TestCase],
    threshold: float | None = None,
    warning_sink: list[str] | None = None,
) -> tuple[list[TestCase], list[dict[str, Any]]]:
    """Remove exact and semantically similar cases, preferring the stronger case."""
    warnings = warning_sink if warning_sink is not None else []
    similarity_threshold = threshold if threshold is not None else get_settings().similarity_threshold
    exact_kept: list[TestCase] = []
    removed: list[dict[str, Any]] = []
    exact_positions: dict[tuple[str, tuple[str, ...], str], int] = {}

    for case in cases:
        key = _exact_key(case)
        existing_index = exact_positions.get(key)
        if existing_index is None:
            exact_positions[key] = len(exact_kept)
            exact_kept.append(case)
        else:
            existing = exact_kept[existing_index]
            winner, loser = _better(existing, case)
            exact_kept[existing_index] = winner
            removed.append(_removed(loser, winner, "Exact duplicate: same requirement, steps, and test data."))

    try:
        model = _load_model()
    except Exception as exc:
        model = None
        warning = f"Semantic deduplication model unavailable; exact deduplication only: {exc}"
        warnings.append(warning)
        logger.warning(warning)
    if model is None:
        warning = "Semantic deduplication unavailable; exact deduplication only."
        if warning not in warnings:
            warnings.append(warning)
        return exact_kept, removed

    semantic_kept: list[TestCase] = []
    vectors_by_case: list[Any] = []
    texts = [_semantic_text(case) for case in exact_kept]
    try:
        vectors = model.encode(texts, normalize_embeddings=True)
    except Exception as exc:
        warning = f"Semantic embedding failed; exact deduplication only: {exc}"
        warnings.append(warning)
        logger.warning(warning)
        return exact_kept, removed

    for case, vector in zip(exact_kept, vectors):
        duplicate_index = None
        duplicate_score = 0.0
        for index, kept in enumerate(semantic_kept):
            if kept.requirement_id != case.requirement_id:
                continue
            if _distinct_boundary_points(kept, case):
                # Adjacent boundary values have nearly identical wording, but
                # each is a distinct assertion point and must remain testable.
                continue
            score = _cosine(vectors_by_case[index], vector)
            if score >= similarity_threshold:
                duplicate_index, duplicate_score = index, score
                break
        if duplicate_index is None:
            semantic_kept.append(case)
            vectors_by_case.append(vector)
            continue
        existing = semantic_kept[duplicate_index]
        winner, loser = _better(existing, case)
        removed.append(_removed(loser, winner, f"Semantic duplicate (cosine similarity {duplicate_score:.3f} >= {similarity_threshold:.2f})."))
        if winner is case:
            semantic_kept[duplicate_index] = case
            vectors_by_case[duplicate_index] = vector

    return semantic_kept, removed


def _exact_key(case: TestCase) -> tuple[str, tuple[str, ...], str]:
    test_data = json.dumps(case.test_data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return case.requirement_id, tuple(case.steps), test_data


def _semantic_text(case: TestCase) -> str:
    return f"{case.title}\n" + "\n".join(case.steps) + f"\n{case.expected_result}"


_BOUNDARY_TITLE = re.compile(
    r"\bat (?:below|above) (?:minimum|maximum)\b|\bat (?:minimum|maximum)\b"
    r"|\bfailed attempt count .* threshold\b|\bdecision combination\b",
    re.I,
)


def _distinct_boundary_points(first: TestCase, second: TestCase) -> bool:
    """Keep differently-valued BVA points even when their prose is similar."""
    first_data = json.dumps(first.test_data, sort_keys=True, separators=(",", ":"))
    second_data = json.dumps(second.test_data, sort_keys=True, separators=(",", ":"))
    preserves_bva = (
        first_data != second_data
        and (_BOUNDARY_TITLE.search(first.title) is not None or _BOUNDARY_TITLE.search(second.title) is not None)
    )
    first_partition = re.search(r"equivalence class:\s*([^()]+)", first.title, re.I)
    second_partition = re.search(r"equivalence class:\s*([^()]+)", second.title, re.I)
    preserves_distinct_partitions = (
        first_data != second_data
        and first_partition is not None
        and second_partition is not None
        and first_partition.group(1).strip().casefold() != second_partition.group(1).strip().casefold()
    )
    # AI cases are still compared to algorithm cases. Protecting labels only
    # among algorithm cases retains the generator's distinct partitions while
    # allowing the configured semantic pass to remove an AI paraphrase.
    if first.source is not TestSource.ALGORITHM or second.source is not TestSource.ALGORITHM:
        return False
    return preserves_bva or preserves_distinct_partitions


def _cosine(left: Any, right: Any) -> float:
    left_values = [float(value) for value in left]
    right_values = [float(value) for value in right]
    if len(left_values) != len(right_values) or not left_values:
        return 0.0
    dot = sum(a * b for a, b in zip(left_values, right_values))
    left_norm = math.sqrt(sum(a * a for a in left_values))
    right_norm = math.sqrt(sum(b * b for b in right_values))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return dot / (left_norm * right_norm)


def _better(first: TestCase, second: TestCase) -> tuple[TestCase, TestCase]:
    return (first, second) if _quality(first) >= _quality(second) else (second, first)


def _quality(case: TestCase) -> tuple[int, int, int]:
    source_score = 1 if case.source is TestSource.ALGORITHM else 0
    priority_score = {Priority.HIGH: 3, Priority.MEDIUM: 2, Priority.LOW: 1}[case.priority]
    detail_score = len(case.title) + sum(len(step) for step in case.steps) + len(case.expected_result) + 20 * len(case.test_data)
    return source_score, priority_score, detail_score


def _removed(loser: TestCase, winner: TestCase, reason: str) -> dict[str, Any]:
    return {
        "removed_tc_id": loser.tc_id,
        "duplicate_of_tc_id": winner.tc_id,
        "reason": reason,
        "case": loser.model_dump(mode="json"),
    }
