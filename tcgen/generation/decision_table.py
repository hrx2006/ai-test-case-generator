"""Decision table cases for Boolean conditions and attempt-count thresholds."""

from __future__ import annotations

import re
from itertools import product
from itertools import islice

from app.models import Requirement, TestCase, TestCaseType
from tcgen.generation.common import make_case

MAX_COMBINATIONS = 16


def generate_decision_table_cases(requirement: Requirement) -> list[TestCase]:
    """Enumerate bounded condition combinations and N-1/N/N+1 count points."""
    cases: list[TestCase] = []
    count_constraint = next((item for item in requirement.constraints if item.operator == "count_threshold" and isinstance(item.value, int)), None)
    if count_constraint:
        threshold = int(count_constraint.value)
        field = count_constraint.subject or "attempts"
        raw_text = requirement.raw_text.casefold()
        is_retry_rule = "retry" in raw_text or "retries" in raw_text
        is_lock_rule = bool(re.search(r"\block(?:ed|out)?\b", raw_text))
        for count, valid, label in [
            (max(0, threshold - 1), True, "before threshold"),
            (threshold, True, "at threshold"),
            (threshold + 1, False, "after threshold"),
        ]:
            if is_retry_rule:
                expected = (
                    f"No retry is triggered before {threshold} failed attempts."
                    if count < threshold else
                    f"The system triggers a retry after the {_ordinal(threshold)} failed attempt."
                    if count == threshold else
                    f"A retry has been triggered by the {_ordinal(threshold)} failure; behavior for additional retries is not specified by this requirement."
                )
                first_step = f"Simulate {count} failed processing attempts and observe retry behavior."
            elif is_lock_rule:
                expected = (
                    "The account remains unlocked before the stated lock threshold."
                    if count < threshold else
                    f"The account is locked after {threshold} failed attempts."
                )
                first_step = f"Perform {count} failed attempts and observe account access."
            else:
                expected = f"Observe the behavior after {count} failed attempts and compare it with the stated requirement."
                first_step = f"Simulate {count} failed attempts and observe the system response."
            cases.append(make_case(
                requirement,
                f"Failed attempt count {label} ({count})",
                TestCaseType.BOUNDARY if valid else TestCaseType.NEGATIVE,
                [first_step, "Record the retry or access response."],
                {field: count},
                expected,
            ))

    conditions = [part.strip() for condition in requirement.conditions for part in _split_conditions(condition)]
    conditions = list(dict.fromkeys(condition for condition in conditions if condition))
    if conditions:
        combinations = islice(product((False, True), repeat=len(conditions)), MAX_COMBINATIONS)
        for index, flags in enumerate(combinations, start=1):
            all_true = all(flags)
            description = "; ".join(f"{condition} = {'true' if flag else 'false'}" for condition, flag in zip(conditions, flags))
            cases.append(make_case(
                requirement,
                f"Decision combination {index}: {description[:70]}",
                TestCaseType.FUNCTIONAL if all_true else TestCaseType.NEGATIVE,
                [f"Set condition values: {description}.", "Execute the requirement and observe the result."],
                {f"condition_{index}": description},
                "The specified action occurs when all stated conditions hold." if all_true
                else "The guarded action does not occur when at least one stated condition is false.",
            ))
    return _prune_redundant(cases)


def _split_conditions(value: str) -> list[str]:
    clause = value.strip().rstrip(".;")
    clause = clause.removeprefix("If ").removeprefix("if ").removeprefix("When ").removeprefix("when ")
    return [part.strip(" ,") for part in re.split(r"\s+(?:and|or)\s+", clause, flags=re.I) if part.strip(" ,")]


def _ordinal(value: int) -> str:
    """Format small integer thresholds as readable English ordinals."""
    if 10 <= value % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(value % 10, "th")
    return f"{value}{suffix}"


def _prune_redundant(cases: list[TestCase]) -> list[TestCase]:
    result: list[TestCase] = []
    seen: set[tuple[str, str]] = set()
    for case in cases:
        signature = (case.title.casefold(), repr(sorted(case.test_data.items())))
        if signature not in seen:
            seen.add(signature)
            result.append(case)
    return result
