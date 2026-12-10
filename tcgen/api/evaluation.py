"""Authenticated evaluation dataset, execution, and history services."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from app.models import Requirement, TestCase
from tcgen.api.auth import connect_database, initialize_database
from tcgen.evaluation.dataset import EvaluationDataset, load_dataset, list_datasets
from tcgen.evaluation.engine import EvaluationResult, evaluate_cases
from tcgen.generation import generate_all
from tcgen.parsing import parse_requirement
from tcgen.validation.pipeline import run_validation


def run_dataset(database_path: str, user_id: int, dataset_key: str = "phase3_v1") -> dict[str, Any]:
    dataset = load_dataset(dataset_key)
    requirements = [
        parse_requirement(item.id, item.text)
        for item in dataset.requirements
    ]
    generated = generate_all(requirements)
    validated = run_validation(requirements, generated)
    result = evaluate_cases(dataset, validated.valid_cases)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    initialize_database(database_path)
    with connect_database(database_path) as connection:
        cursor = connection.execute(
            "INSERT INTO evaluation_runs (user_id, dataset_key, dataset_name, dataset_version, result_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, dataset_key, result.dataset_name, result.dataset_version, result.model_dump_json(), now),
        )
        run_id = int(cursor.lastrowid)
    return {"id": run_id, "created_at": now, **result.model_dump(mode="json")}


def get_results(database_path: str, user_id: int, limit: int = 20) -> list[dict[str, Any]]:
    initialize_database(database_path)
    with connect_database(database_path) as connection:
        rows = connection.execute(
            "SELECT id, dataset_key, dataset_name, dataset_version, result_json, created_at FROM evaluation_runs WHERE user_id = ? ORDER BY created_at DESC, id DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
    results = []
    for row in rows:
        payload = json.loads(row["result_json"])
        results.append({"id": int(row["id"]), "dataset_key": row["dataset_key"], "created_at": row["created_at"], **payload})
    return results


def get_summary(database_path: str, user_id: int) -> dict[str, Any]:
    datasets = list_datasets()
    results = get_results(database_path, user_id, limit=1)
    return {"datasets": datasets, "latest": results[0] if results else None}
