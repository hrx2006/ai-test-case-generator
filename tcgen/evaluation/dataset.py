"""Load and validate the versioned, manually verified evaluation dataset."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class EvaluationRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1)
    domain: str = Field(min_length=1)
    category: str = Field(min_length=1)
    text: str = Field(min_length=1)


class ExpectedCase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1)
    requirement_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    preconditions: list[str] = Field(default_factory=list)
    steps: list[str] = Field(min_length=1)
    expected_result: str = Field(min_length=1)
    category: str = Field(min_length=1)

    @field_validator("category")
    @classmethod
    def category_is_supported(cls, value: str) -> str:
        normalized = value.casefold()
        if normalized not in {"positive", "negative", "boundary", "edge"}:
            raise ValueError("Expected case category must be positive, negative, boundary, or edge.")
        return normalized


class EvaluationDataset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    methodology: str = Field(min_length=1)
    requirements: list[EvaluationRequirement] = Field(min_length=1)
    expected_cases: list[ExpectedCase] = Field(default_factory=list)

    @field_validator("expected_cases")
    @classmethod
    def expected_cases_reference_known_requirements(cls, value: list[ExpectedCase], info):
        requirements = {item.id for item in info.data.get("requirements", [])}
        missing = sorted({item.requirement_id for item in value} - requirements)
        if missing:
            raise ValueError(f"Expected cases reference unknown requirements: {missing}")
        return value


DATASET_ROOT = Path(__file__).resolve().parents[2] / "data" / "evaluation"


def load_dataset(name: str = "phase3_v1") -> EvaluationDataset:
    """Load one bundled dataset by safe name."""
    if not name.replace("_", "").isalnum():
        raise ValueError("Invalid evaluation dataset name.")
    path = DATASET_ROOT / f"{name}.json"
    if path.parent != DATASET_ROOT or not path.is_file():
        raise ValueError(f"Evaluation dataset '{name}' was not found.")
    try:
        return EvaluationDataset.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not load evaluation dataset '{name}': {exc}") from exc


def list_datasets() -> list[dict[str, Any]]:
    return [
        {
            "name": dataset.name,
            "key": path.stem,
            "version": dataset.version,
            "requirements": len(dataset.requirements),
            "expected_cases": len(dataset.expected_cases),
            "methodology": dataset.methodology,
        }
        for path in sorted(DATASET_ROOT.glob("*.json"))
        for dataset in [EvaluationDataset.model_validate(json.loads(path.read_text(encoding="utf-8")))]
    ]
