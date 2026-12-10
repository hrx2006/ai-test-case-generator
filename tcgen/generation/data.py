"""Deterministic test data helpers backed by Faker."""

from __future__ import annotations

import hashlib
import re
from datetime import date
from typing import Any

try:
    from faker import Faker
except ImportError:  # Allows rule-only use before optional project dependencies are installed.
    Faker = None  # type: ignore[assignment,misc]

from app.models.requirement import Constraint


class _FallbackFaker:
    """Small deterministic fallback for environments where requirements are not installed."""

    def __init__(self, seed: int) -> None:
        self.seed = seed

    def email(self) -> str:
        return f"tester{self.seed % 10000:04d}@example.test"

    def phone_number(self) -> str:
        return f"+1-202-555-{self.seed % 10000:04d}"

    def date(self) -> str:
        return date(2025, 1, self.seed % 27 + 1).isoformat()

    def user_name(self) -> str:
        return f"tester_{self.seed % 10000:04d}"

    def name(self) -> str:
        return "Taylor Example"


def _fake(field: str, constraint: Constraint | None = None):
    """Create an independently seeded Faker instance for reproducible values."""
    key = f"{field}|{constraint.operator if constraint else ''}|{constraint.value if constraint else ''}"
    seed = int.from_bytes(hashlib.sha256(key.encode("utf-8")).digest()[:4], "big")
    if Faker is None:
        return _FallbackFaker(seed)
    fake = Faker("en_US")
    fake.seed_instance(seed)
    return fake


def valid_value(field: str, constraint: Constraint | None = None) -> str | int | float | bool | None:
    """Return a realistic representative value compatible with the known constraints."""
    name = field.casefold().replace("_", " ")
    if constraint and constraint.operator == "enum" and isinstance(constraint.value, str):
        choices = [item.strip() for item in constraint.value.split("|") if item.strip()]
        if choices:
            return choices[0]
    fake = _fake(field, constraint)
    if "email" in name:
        return fake.email()
    if "phone" in name:
        return fake.phone_number()
    if "date" in name:
        return fake.date()
    if "card" in name:
        return "0000000000000000"  # intentionally synthetic, never a usable payment card
    if "age" in name:
        limits = _numeric_bounds(constraint)
        return int((limits[0] + limits[1]) / 2) if limits else 35
    if "amount" in name or "price" in name:
        limits = _numeric_bounds(constraint)
        return (limits[0] + limits[1]) / 2 if limits else 42.50
    if "password" in name:
        low, high = _length_bounds(constraint)
        size = max(8, low or 8)
        if high is not None:
            size = min(size, high)
        return "S3cure!" + "x" * max(1, size - 7)
    if "username" in name:
        return fake.user_name()
    if "name" in name:
        return fake.name()
    if "email" in name:
        return fake.email()
    if "attempt" in name:
        return 1
    return "sample-value"


def invalid_value(
    field: str,
    constraint: Constraint | None,
    kind: str,
) -> str | int | float | bool | None:
    """Return a deterministic invalid representative for a named failure class."""
    name = field.casefold().replace("_", " ")
    if kind in {"empty", "null", "null_like"}:
        return None if kind != "empty" else ""
    if kind in {"whitespace", "spaces"}:
        return "   "
    if kind == "below":
        bounds = _numeric_bounds(constraint)
        low, _ = bounds if bounds else (0, 1)
        return low - 1
    if kind == "above":
        bounds = _numeric_bounds(constraint)
        _, high = bounds if bounds else (0, 1)
        return high + 1
    if kind == "too_short":
        bounds = _length_bounds(constraint)
        return "x" * max(0, (bounds[0] or 1) - 1)
    if kind == "too_long":
        bounds = _length_bounds(constraint)
        size = bounds[1] if bounds[1] is not None else bounds[0]
        return "x" * ((size or 1) + 1)
    if kind == "wrong_type":
        return "not-a-number" if any(term in name for term in ("age", "amount", "count")) else 12345
    if kind == "invalid_format":
        if "email" in name:
            return "not-an-email"
        if "phone" in name:
            return "phone??"
        if "date" in name:
            return "31/31/not-a-date"
        if "card" in name:
            return "1234"
        if "numeric" in name or "amount" in name:
            return "12A.50"
        return "<>{}[]\\/!?"
    if kind == "invalid_enum":
        return "not-an-allowed-value"
    if kind == "special_characters":
        return "<>\"'&;\\/!?"
    if kind == "long":
        return "x" * 256
    if kind == "spaces_around":
        return f"  {valid_value(field, constraint)}  "
    return f"invalid-{kind}"


def _length_bounds(constraint: Constraint | None) -> tuple[int | None, int | None]:
    if not constraint:
        return None, None
    op, value = constraint.operator, constraint.value
    if op == "length_range" and isinstance(value, str) and "-" in value:
        left, right = value.split("-", 1)
        return int(left), int(right)
    if isinstance(value, int) and op in {"length_min", "minimum"}:
        return value, None
    if isinstance(value, int) and op in {"length_max", "maximum"}:
        return None, value
    if isinstance(value, int) and op == "length_exact":
        return value, value
    return None, None


def _numeric_bounds(constraint: Constraint | None) -> tuple[float, float] | None:
    if not constraint:
        return None
    value = constraint.value
    if constraint.operator == "range_inclusive" and isinstance(value, str) and "-" in value:
        left, right = value.split("-", 1)
        return float(left), float(right)
    if isinstance(value, (int, float)):
        if constraint.operator in {"minimum", "greater_than"}:
            return float(value), float(value) + 100
        if constraint.operator in {"maximum", "less_than"}:
            return float(value) - 100, float(value)
    return None
