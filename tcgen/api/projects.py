"""SQLite-backed project persistence and Pydantic contracts for saved test suites."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models import CoverageReport, Requirement, TestCase
from tcgen.api.auth import connect_database, initialize_database
from tcgen.validation.coverage import compute_coverage
from tcgen.validation.traceability import build_traceability_matrix, build_traceability_rows

MAX_PROJECT_PAYLOAD_BYTES = 5 * 1024 * 1024
MAX_TITLE_LENGTH = 200
MAX_FILENAME_LENGTH = 255
MAX_REQUIREMENTS = 2_000
MAX_TEST_CASES = 10_000

_SORT_COLUMNS: dict[str, str] = {
    "updated_at": "updated_at",
    "created_at": "created_at",
    "title": "title COLLATE NOCASE",
}
_SORT_ORDERS: dict[str, str] = {
    "asc": "ASC",
    "desc": "DESC",
}


class ProjectCreateRequest(BaseModel):
    """Payload to save a generated/reviewed test suite as a persistent project."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=MAX_TITLE_LENGTH)
    source_filename: str = Field(default="", max_length=MAX_FILENAME_LENGTH)
    requirements: list[Requirement] = Field(min_length=1, max_length=MAX_REQUIREMENTS)
    test_cases: list[TestCase] = Field(default_factory=list, max_length=MAX_TEST_CASES)
    flagged_requirements: list[Requirement] | None = Field(default=None, max_length=MAX_REQUIREMENTS)
    ai_stats: dict[str, int | str] = Field(default_factory=dict)
    coverage_report: CoverageReport | None = None
    traceability: list[dict[str, Any]] | None = Field(default=None, max_length=MAX_REQUIREMENTS)
    warnings: list[str] = Field(default_factory=list, max_length=500)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Project title cannot be blank.")
        return cleaned

    @field_validator("source_filename")
    @classmethod
    def validate_source_filename(cls, value: str) -> str:
        cleaned = value.replace("\x00", "").strip()
        return Path(cleaned).name if cleaned else ""


class ProjectUpdateRequest(BaseModel):
    """Payload to update an existing saved project."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=1, max_length=MAX_TITLE_LENGTH)
    source_filename: str | None = Field(default=None, max_length=MAX_FILENAME_LENGTH)
    requirements: list[Requirement] | None = Field(default=None, min_length=1, max_length=MAX_REQUIREMENTS)
    test_cases: list[TestCase] | None = Field(default=None, max_length=MAX_TEST_CASES)
    flagged_requirements: list[Requirement] | None = Field(default=None, max_length=MAX_REQUIREMENTS)
    ai_stats: dict[str, int | str] | None = None
    coverage_report: CoverageReport | None = None
    traceability: list[dict[str, Any]] | None = Field(default=None, max_length=MAX_REQUIREMENTS)
    warnings: list[str] | None = Field(default=None, max_length=500)
    metadata: dict[str, Any] | None = None

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Project title cannot be blank.")
        return cleaned

    @field_validator("source_filename")
    @classmethod
    def validate_source_filename(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.replace("\x00", "").strip()
        return Path(cleaned).name if cleaned else ""

    @model_validator(mode="after")
    def require_at_least_one_field(self) -> "ProjectUpdateRequest":
        fields = (
            self.title,
            self.source_filename,
            self.requirements,
            self.test_cases,
            self.flagged_requirements,
            self.ai_stats,
            self.coverage_report,
            self.traceability,
            self.warnings,
            self.metadata,
        )
        if all(item is None for item in fields):
            raise ValueError("Provide at least one project field to update.")
        return self


def _utc_now_iso(after: str | None = None) -> str:
    now = datetime.now(timezone.utc)
    if after:
        try:
            previous = datetime.fromisoformat(after.replace("Z", "+00:00"))
            if now <= previous:
                now = previous + timedelta(microseconds=1)
        except ValueError:
            pass
    return now.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _dump_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _load_json(raw: str, fallback: Any) -> Any:
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return fallback


def _build_derived_fields(
    requirements: list[Requirement],
    test_cases: list[TestCase],
    flagged_requirements: list[Requirement] | None,
    coverage_report: CoverageReport | None,
    traceability: list[dict[str, Any]] | None,
) -> tuple[list[dict[str, Any]], dict[str, Any], list[dict[str, Any]]]:
    flagged = (
        flagged_requirements
        if flagged_requirements is not None
        else [req for req in requirements if req.needs_review]
    )
    resolved_coverage = (
        coverage_report
        if coverage_report is not None
        else compute_coverage(requirements, test_cases)
    )
    if traceability is not None:
        resolved_traceability = traceability
    else:
        matrix = build_traceability_matrix(requirements, test_cases)
        resolved_traceability = build_traceability_rows(requirements, matrix)
    return (
        [item.model_dump(mode="json") for item in flagged],
        resolved_coverage.model_dump(mode="json"),
        resolved_traceability,
    )


def _row_to_project(row: sqlite3.Row) -> dict[str, Any]:
    requirements = _load_json(row["requirements_json"], [])
    test_cases = _load_json(row["test_cases_json"], [])
    flagged_requirements = _load_json(row["flagged_requirements_json"], [])
    ai_stats = _load_json(row["ai_stats_json"], {})
    coverage_report = _load_json(row["coverage_report_json"], {})
    traceability = _load_json(row["traceability_json"], [])
    warnings = _load_json(row["warnings_json"], [])
    metadata = _load_json(row["metadata_json"], {})
    return {
        "id": int(row["id"]),
        "title": str(row["title"]),
        "source_filename": str(row["source_filename"]),
        "requirements": requirements,
        "test_cases": test_cases,
        "flagged_requirements": flagged_requirements,
        "ai_stats": ai_stats,
        "coverage_report": coverage_report,
        "traceability": traceability,
        "warnings": warnings,
        "metadata": metadata,
        "requirements_count": len(requirements),
        "test_cases_count": len(test_cases),
        "flagged_count": len(flagged_requirements),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _row_to_summary(row: sqlite3.Row) -> dict[str, Any]:
    requirements = _load_json(row["requirements_json"], [])
    test_cases = _load_json(row["test_cases_json"], [])
    flagged_requirements = _load_json(row["flagged_requirements_json"], [])
    coverage_report = _load_json(row["coverage_report_json"], {})
    return {
        "id": int(row["id"]),
        "title": str(row["title"]),
        "source_filename": str(row["source_filename"]),
        "requirements_count": len(requirements),
        "test_cases_count": len(test_cases),
        "flagged_count": len(flagged_requirements),
        "coverage_percent": coverage_report.get("coverage_percent", 0.0),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def create_project(
    database_path: str | Path,
    user_id: int,
    payload: ProjectCreateRequest,
) -> dict[str, Any]:
    """Persist a new project owned by ``user_id``."""
    initialize_database(database_path)
    now = _utc_now_iso()
    flagged_data, coverage_data, traceability_data = _build_derived_fields(
        payload.requirements,
        payload.test_cases,
        payload.flagged_requirements,
        payload.coverage_report,
        payload.traceability,
    )
    requirements_data = [item.model_dump(mode="json") for item in payload.requirements]
    test_cases_data = [item.model_dump(mode="json") for item in payload.test_cases]
    with connect_database(database_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO projects (
                user_id,
                title,
                source_filename,
                requirements_json,
                test_cases_json,
                flagged_requirements_json,
                ai_stats_json,
                coverage_report_json,
                traceability_json,
                warnings_json,
                metadata_json,
                created_at,
                updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                payload.title,
                payload.source_filename,
                _dump_json(requirements_data),
                _dump_json(test_cases_data),
                _dump_json(flagged_data),
                _dump_json(payload.ai_stats),
                _dump_json(coverage_data),
                _dump_json(traceability_data),
                _dump_json(payload.warnings),
                _dump_json(payload.metadata),
                now,
                now,
            ),
        )
        row = connection.execute(
            "SELECT * FROM projects WHERE id = ? AND user_id = ?",
            (cursor.lastrowid, user_id),
        ).fetchone()
    if row is None:
        raise RuntimeError("Saved project could not be reloaded.")
    return _row_to_project(row)


def list_projects(
    database_path: str | Path,
    user_id: int,
    *,
    limit: int = 20,
    offset: int = 0,
    sort_by: Literal["updated_at", "created_at", "title"] = "updated_at",
    order: Literal["asc", "desc"] = "desc",
    search: str | None = None,
) -> dict[str, Any]:
    """Return paginated project summaries owned by ``user_id``."""
    initialize_database(database_path)
    sort_column = _SORT_COLUMNS.get(sort_by, "updated_at")
    sort_order = _SORT_ORDERS.get(order, "DESC")
    search_value = (search or "").strip()
    where_sql = "WHERE user_id = ?"
    query_params: list[Any] = [user_id]
    if search_value:
        where_sql += " AND (title LIKE ? COLLATE NOCASE OR source_filename LIKE ? COLLATE NOCASE)"
        pattern = f"%{search_value}%"
        query_params.extend([pattern, pattern])
    with connect_database(database_path) as connection:
        total_row = connection.execute(
            f"SELECT COUNT(*) AS count FROM projects {where_sql}",
            query_params,
        ).fetchone()
        total = int(total_row["count"]) if total_row is not None else 0
        rows = connection.execute(
            f"""
            SELECT id, title, source_filename, requirements_json, test_cases_json,
                   flagged_requirements_json, coverage_report_json, created_at, updated_at
            FROM projects
            {where_sql}
            ORDER BY {sort_column} {sort_order}, id {sort_order}
            LIMIT ? OFFSET ?
            """,
            (*query_params, limit, offset),
        ).fetchall()
    return {
        "projects": [_row_to_summary(row) for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
        "search": search_value,
    }


def project_statistics(database_path: str | Path, user_id: int) -> dict[str, int]:
    """Return aggregate counts for the authenticated user's dashboard."""
    initialize_database(database_path)
    with connect_database(database_path) as connection:
        rows = connection.execute(
            "SELECT requirements_json, test_cases_json FROM projects WHERE user_id = ?",
            (user_id,),
        ).fetchall()
    return {
        "projects": len(rows),
        "requirements": sum(len(_load_json(row["requirements_json"], [])) for row in rows),
        "test_cases": sum(len(_load_json(row["test_cases_json"], [])) for row in rows),
    }


def get_project(
    database_path: str | Path,
    user_id: int,
    project_id: int,
) -> dict[str, Any] | None:
    """Return the complete saved project if owned by ``user_id``, else ``None``."""
    initialize_database(database_path)
    with connect_database(database_path) as connection:
        row = connection.execute(
            "SELECT * FROM projects WHERE id = ? AND user_id = ?",
            (project_id, user_id),
        ).fetchone()
    return _row_to_project(row) if row is not None else None


def update_project(
    database_path: str | Path,
    user_id: int,
    project_id: int,
    payload: ProjectUpdateRequest,
) -> dict[str, Any] | None:
    """Update an existing project owned by ``user_id`` and bump ``updated_at``."""
    initialize_database(database_path)
    with connect_database(database_path) as connection:
        existing_row = connection.execute(
            "SELECT * FROM projects WHERE id = ? AND user_id = ?",
            (project_id, user_id),
        ).fetchone()
        if existing_row is None:
            return None
        existing = _row_to_project(existing_row)

        requirements = (
            payload.requirements
            if payload.requirements is not None
            else [Requirement.model_validate(item) for item in existing["requirements"]]
        )
        test_cases = (
            payload.test_cases
            if payload.test_cases is not None
            else [TestCase.model_validate(item) for item in existing["test_cases"]]
        )

        if payload.flagged_requirements is not None:
            flagged_reqs: list[Requirement] | None = payload.flagged_requirements
        elif payload.requirements is not None:
            flagged_reqs = None
        else:
            flagged_reqs = [
                Requirement.model_validate(item)
                for item in existing["flagged_requirements"]
            ]

        recompute_derived = payload.requirements is not None or payload.test_cases is not None
        if payload.coverage_report is not None:
            coverage_report: CoverageReport | None = payload.coverage_report
        elif recompute_derived:
            coverage_report = None
        else:
            coverage_report = CoverageReport.model_validate(existing["coverage_report"])

        if payload.traceability is not None:
            traceability: list[dict[str, Any]] | None = payload.traceability
        elif recompute_derived:
            traceability = None
        else:
            traceability = existing["traceability"]

        flagged_data, coverage_data, traceability_data = _build_derived_fields(
            requirements,
            test_cases,
            flagged_reqs,
            coverage_report,
            traceability,
        )

        title = payload.title if payload.title is not None else existing["title"]
        source_filename = (
            payload.source_filename
            if payload.source_filename is not None
            else existing["source_filename"]
        )
        ai_stats = payload.ai_stats if payload.ai_stats is not None else existing["ai_stats"]
        warnings = payload.warnings if payload.warnings is not None else existing["warnings"]
        metadata = payload.metadata if payload.metadata is not None else existing["metadata"]
        updated_at = _utc_now_iso(after=existing["updated_at"])

        connection.execute(
            """
            UPDATE projects
            SET title = ?,
                source_filename = ?,
                requirements_json = ?,
                test_cases_json = ?,
                flagged_requirements_json = ?,
                ai_stats_json = ?,
                coverage_report_json = ?,
                traceability_json = ?,
                warnings_json = ?,
                metadata_json = ?,
                updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (
                title,
                source_filename,
                _dump_json([item.model_dump(mode="json") for item in requirements]),
                _dump_json([item.model_dump(mode="json") for item in test_cases]),
                _dump_json(flagged_data),
                _dump_json(ai_stats),
                _dump_json(coverage_data),
                _dump_json(traceability_data),
                _dump_json(warnings),
                _dump_json(metadata),
                updated_at,
                project_id,
                user_id,
            ),
        )
        updated_row = connection.execute(
            "SELECT * FROM projects WHERE id = ? AND user_id = ?",
            (project_id, user_id),
        ).fetchone()
    return _row_to_project(updated_row) if updated_row is not None else None


def delete_project(
    database_path: str | Path,
    user_id: int,
    project_id: int,
) -> bool:
    """Delete a project owned by ``user_id``. Returns True if a row was deleted."""
    initialize_database(database_path)
    with connect_database(database_path) as connection:
        cursor = connection.execute(
            "DELETE FROM projects WHERE id = ? AND user_id = ?",
            (project_id, user_id),
        )
    return cursor.rowcount > 0
