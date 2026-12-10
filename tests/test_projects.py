"""Comprehensive tests for SQLite project persistence, isolation, pagination, and regression flows."""

from __future__ import annotations

import sqlite3
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from tcgen.api import auth
from tcgen.api.projects import MAX_PROJECT_PAYLOAD_BYTES
from tcgen.api.main import app, settings


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    path = tmp_path / "projects-test.sqlite3"
    monkeypatch.setattr(settings, "auth_db_path", str(path))
    monkeypatch.setattr(auth, "PASSWORD_ITERATIONS", 1_000)
    return path


def _register_client(email_prefix: str = "user") -> TestClient:
    client = TestClient(app)
    response = client.post(
        "/auth/register",
        json={
            "email": f"{email_prefix}-{uuid4().hex}@example.test",
            "display_name": f"{email_prefix.title()} Tester",
            "password": "strong-test-password",
        },
    )
    assert response.status_code == 201
    return client


def _sample_project_payload(title: str = "Login Test Suite", source_filename: str = "sample_login.txt") -> dict:
    return {
        "title": title,
        "source_filename": source_filename,
        "requirements": [
            {
                "requirement_id": "FR-1",
                "raw_text": "The system must accept a valid email address.",
                "actor": "system",
                "action": "accept",
                "object": "email",
                "conditions": [],
                "input_fields": [{"name": "email", "data_type": "email", "description": None}],
                "constraints": [
                    {
                        "subject": "email",
                        "operator": "format",
                        "value": "email",
                        "description": "valid email format",
                    }
                ],
                "needs_review": False,
                "review_reason": None,
            },
            {
                "requirement_id": "FR-2",
                "raw_text": "The system should be fast.",
                "actor": "system",
                "action": "be",
                "object": "fast",
                "conditions": [],
                "input_fields": [],
                "constraints": [],
                "needs_review": True,
                "review_reason": "Vague wording needs a measurable definition: fast.",
            },
        ],
        "test_cases": [
            {
                "tc_id": "TC_001",
                "requirement_id": "FR-1",
                "title": "Accept valid email",
                "type": "functional",
                "preconditions": ["Login page is open"],
                "steps": ["1. Enter user@example.test", "2. Click submit"],
                "test_data": {"email": "user@example.test"},
                "expected_result": "The email is accepted and login proceeds.",
                "priority": "High",
                "source": "algorithm",
            },
            {
                "tc_id": "TC_002",
                "requirement_id": "FR-1",
                "title": "Reject invalid email",
                "type": "negative",
                "preconditions": ["Login page is open"],
                "steps": ["1. Enter invalid-email", "2. Click submit"],
                "test_data": {"email": "invalid-email"},
                "expected_result": "Validation error is displayed for the email field.",
                "priority": "Medium",
                "source": "ai",
            },
        ],
        "flagged_requirements": [
            {
                "requirement_id": "FR-2",
                "raw_text": "The system should be fast.",
                "actor": "system",
                "action": "be",
                "object": "fast",
                "conditions": [],
                "input_fields": [],
                "constraints": [],
                "needs_review": True,
                "review_reason": "Vague wording needs a measurable definition: fast.",
            }
        ],
        "ai_stats": {"backend_used": "off", "calls_made": 0, "cases_added": 1, "failures": 0},
        "warnings": ["AI was requested but AI_BACKEND is off."],
        "metadata": {
            "removed_duplicates": [{"removed_tc_id": "TC_999", "duplicate_of_tc_id": "TC_001", "reason": "Exact duplicate"}],
            "rejected_cases": [],
        },
    }


def test_create_list_get_update_delete_project(db_path) -> None:
    with _register_client("owner") as client:
        # 1. Create project
        created = client.post("/projects", json=_sample_project_payload())
        assert created.status_code == 201
        project = created.json()
        project_id = project["id"]
        assert project["title"] == "Login Test Suite"
        assert project["source_filename"] == "sample_login.txt"
        assert project["requirements_count"] == 2
        assert project["test_cases_count"] == 2
        assert project["coverage_report"]["covered_requirements"] == 1
        assert project["coverage_report"]["coverage_percent"] == 100.0
        assert len(project["traceability"]) == 2
        assert project["metadata"]["removed_duplicates"][0]["removed_tc_id"] == "TC_999"

        # 2. List projects
        listed = client.get("/projects")
        assert listed.status_code == 200
        listing = listed.json()
        assert listing["total"] == 1
        assert len(listing["projects"]) == 1
        summary = listing["projects"][0]
        assert summary["id"] == project_id
        assert summary["title"] == "Login Test Suite"
        assert summary["source_filename"] == "sample_login.txt"
        assert summary["requirements_count"] == 2
        assert summary["test_cases_count"] == 2
        dashboard = client.get("/projects/summary")
        assert dashboard.status_code == 200
        assert dashboard.json() == {"projects": 1, "requirements": 2, "test_cases": 2}
        assert client.get("/projects?search=Login").json()["total"] == 1
        assert client.get("/projects?search=does-not-exist").json()["total"] == 0

        # 3. Open / get project
        fetched = client.get(f"/projects/{project_id}")
        assert fetched.status_code == 200
        assert fetched.json()["test_cases"][0]["title"] == "Accept valid email"
        assert fetched.json()["flagged_requirements"][0]["requirement_id"] == "FR-2"

        # 4. Update project title
        title_update = client.put(f"/projects/{project_id}", json={"title": "Renamed Login Suite"})
        assert title_update.status_code == 200
        renamed = title_update.json()
        assert renamed["title"] == "Renamed Login Suite"
        assert renamed["created_at"] == project["created_at"]
        assert renamed["updated_at"] > project["updated_at"]

        # 5. Update edited test cases
        edited_cases = list(renamed["test_cases"])
        edited_cases[0] = {**edited_cases[0], "title": "Edited valid email case", "priority": "Low"}
        edited_cases.append(
            {
                "tc_id": "TC_UI_003",
                "requirement_id": "FR-1",
                "title": "Manual boundary case",
                "type": "boundary",
                "preconditions": [],
                "steps": ["1. Submit 254-char email"],
                "test_data": {"email": "a" * 240 + "@example.test"},
                "expected_result": "Email at maximum length is accepted.",
                "priority": "High",
                "source": "algorithm",
            }
        )
        cases_update = client.put(f"/projects/{project_id}", json={"test_cases": edited_cases})
        assert cases_update.status_code == 200
        updated = cases_update.json()
        assert updated["test_cases_count"] == 3
        assert updated["test_cases"][0]["title"] == "Edited valid email case"
        assert updated["coverage_report"]["total_test_cases"] == 3
        assert updated["updated_at"] > renamed["updated_at"]
        assert client.get("/projects").json()["total"] == 1

        # 6. Delete project
        deleted = client.delete(f"/projects/{project_id}")
        assert deleted.status_code == 200
        assert deleted.json()["status"] == "deleted"
        assert client.get(f"/projects/{project_id}").status_code == 404
        assert client.get("/projects").json()["total"] == 0


def test_empty_invalid_oversized_and_forged_user_id_rejected(db_path) -> None:
    with _register_client("validator") as client:
        # 7a. Empty requirements
        empty_reqs = client.post(
            "/projects",
            json={"title": "Empty", "requirements": [], "test_cases": []},
        )
        assert empty_reqs.status_code == 422

        # 7b. Blank title
        payload = _sample_project_payload(title="   ")
        assert client.post("/projects", json=payload).status_code == 422

        # 7c. Invalid TestCase schema (empty steps)
        bad_case_payload = _sample_project_payload()
        bad_case_payload["test_cases"][0]["steps"] = []
        assert client.post("/projects", json=bad_case_payload).status_code == 422

        # 7d. Forged user_id in request body rejected (extra="forbid")
        forged_payload = _sample_project_payload()
        forged_payload["user_id"] = 99999
        assert client.post("/projects", json=forged_payload).status_code == 422

        # 7e. Empty PUT update rejected
        created = client.post("/projects", json=_sample_project_payload())
        assert created.status_code == 201
        project_id = created.json()["id"]
        assert client.put(f"/projects/{project_id}", json={}).status_code == 422

        # 7f. Oversized payload rejected with 413
        oversized = _sample_project_payload()
        oversized["warnings"] = ["x" * (MAX_PROJECT_PAYLOAD_BYTES + 1024)]
        too_large = client.post("/projects", json=oversized)
        assert too_large.status_code == 413


def test_projects_require_authentication(db_path) -> None:
    with TestClient(app) as anon:
        assert anon.get("/projects").status_code == 401
        assert anon.get("/projects/summary").status_code == 401
        assert anon.post("/projects", json=_sample_project_payload()).status_code == 401
        assert anon.get("/projects/1").status_code == 401
        assert anon.put("/projects/1", json={"title": "Nope"}).status_code == 401
        assert anon.delete("/projects/1").status_code == 401


def test_project_search_treats_wildcards_as_data(db_path) -> None:
    with _register_client("search") as client:
        assert client.post("/projects", json=_sample_project_payload(title="Private Banking Plan")).status_code == 201
        assert client.get("/projects?search=%25%27%20OR%201%3D1--").json()["projects"] == []


def test_user_cannot_read_update_or_delete_another_users_project(db_path) -> None:
    with _register_client("alice") as alice, _register_client("bob") as bob:
        created = alice.post("/projects", json=_sample_project_payload(title="Alice Secret Suite"))
        assert created.status_code == 201
        alice_project_id = created.json()["id"]

        # 9. Bob cannot list or read Alice's project
        assert bob.get("/projects").json()["projects"] == []
        assert bob.get(f"/projects/{alice_project_id}").status_code == 404

        # 10. Bob cannot update Alice's project
        assert bob.put(f"/projects/{alice_project_id}", json={"title": "Hacked"}).status_code == 404
        assert alice.get(f"/projects/{alice_project_id}").json()["title"] == "Alice Secret Suite"

        # 11. Bob cannot delete Alice's project
        assert bob.delete(f"/projects/{alice_project_id}").status_code == 404
        assert alice.get(f"/projects/{alice_project_id}").status_code == 200

        # Nonexistent project returns 404
        assert alice.get("/projects/999999").status_code == 404
        assert alice.put("/projects/999999", json={"title": "Missing"}).status_code == 404
        assert alice.delete("/projects/999999").status_code == 404


def test_persistence_across_restart_and_safe_migration(db_path) -> None:
    email = f"persist-{uuid4().hex}@example.test"
    password = "persistent-password"

    # Simulate pre-existing legacy DB having only users + sessions before projects table exists
    with sqlite3.connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                display_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at INTEGER NOT NULL
            );
            """
        )

    with TestClient(app) as first_run:
        reg = first_run.post(
            "/auth/register",
            json={"email": email, "display_name": "Persist User", "password": password},
        )
        assert reg.status_code == 201
        saved = first_run.post("/projects", json=_sample_project_payload(title="Survives Restart"))
        assert saved.status_code == 201
        project_id = saved.json()["id"]

    # New TestClient simulating app restart against the same SQLite database
    with TestClient(app) as restarted:
        login = restarted.post("/auth/login", json={"email": email, "password": password})
        assert login.status_code == 200
        listed = restarted.get("/projects").json()
        assert listed["total"] == 1
        reopened = restarted.get(f"/projects/{project_id}")
        assert reopened.status_code == 200
        data = reopened.json()
        assert data["title"] == "Survives Restart"
        assert data["test_cases_count"] == 2

        # Export reopened project to verify end-to-end compatibility
        export_resp = restarted.post(
            "/export-reviewed/xlsx",
            json={
                "test_cases": data["test_cases"],
                "requirements": data["requirements"],
                "ai_stats": data["ai_stats"],
            },
        )
        assert export_resp.status_code == 200
        assert export_resp.content[:2] == b"PK"


def test_foreign_key_cascade_deletes_user_projects(db_path) -> None:
    with _register_client("u1") as u1, _register_client("u2") as u2:
        u1_id = u1.get("/auth/me").json()["id"]
        u2_id = u2.get("/auth/me").json()["id"]
        p1 = u1.post("/projects", json=_sample_project_payload(title="U1 Project")).json()["id"]
        p2 = u2.post("/projects", json=_sample_project_payload(title="U2 Project")).json()["id"]

        with auth.connect_database(db_path) as conn:
            conn.execute("DELETE FROM users WHERE id = ?", (u1_id,))

        with auth.connect_database(db_path) as conn:
            remaining_u1 = conn.execute("SELECT * FROM projects WHERE id = ?", (p1,)).fetchone()
            remaining_u2 = conn.execute("SELECT * FROM projects WHERE id = ?", (p2,)).fetchone()
            assert remaining_u1 is None
            assert remaining_u2 is not None
            assert int(remaining_u2["user_id"]) == u2_id


def test_pagination_and_sorting(db_path) -> None:
    with _register_client("pager") as client:
        p1 = client.post("/projects", json=_sample_project_payload(title="Beta")).json()["id"]
        p2 = client.post("/projects", json=_sample_project_payload(title="Alpha")).json()["id"]
        p3 = client.post("/projects", json=_sample_project_payload(title="Gamma")).json()["id"]

        # Default sort: updated_at desc -> p3, p2, p1
        default_page = client.get("/projects?limit=2&offset=0").json()
        assert default_page["total"] == 3
        assert [p["id"] for p in default_page["projects"]] == [p3, p2]

        page_two = client.get("/projects?limit=2&offset=2").json()
        assert [p["id"] for p in page_two["projects"]] == [p1]

        # Updating p1 moves it to the top of updated_at desc
        client.put(f"/projects/{p1}", json={"title": "Beta Updated"})
        after_update = client.get("/projects?sort_by=updated_at&order=desc").json()
        assert [p["id"] for p in after_update["projects"]] == [p1, p3, p2]

        # Sort by title ascending
        by_title = client.get("/projects?sort_by=title&order=asc").json()
        assert [p["title"] for p in by_title["projects"]] == ["Alpha", "Beta Updated", "Gamma"]


def test_generate_includes_requirements_and_roundtrips_through_projects(db_path, monkeypatch) -> None:
    monkeypatch.setattr("tcgen.validation.dedupe._load_model", lambda: None)
    with _register_client("flow") as client:
        sample = open("data/samples/sample_login.txt", "rb").read()
        gen = client.post("/generate", files={"file": ("sample_login.txt", sample, "text/plain")})
        assert gen.status_code == 200
        body = gen.json()
        assert body["requirements"]

        saved = client.post(
            "/projects",
            json={
                "title": "Generated Login Suite",
                "source_filename": "sample_login.txt",
                "requirements": body["requirements"],
                "test_cases": body["test_cases"],
                "flagged_requirements": body["flagged_requirements"],
                "ai_stats": body["ai_stats"],
                "coverage_report": body["coverage_report"],
                "traceability": body["traceability"],
                "warnings": body["warnings"],
                "metadata": {
                    "removed_duplicates": body["removed_duplicates"],
                    "rejected_cases": body["rejected_cases"],
                },
            },
        )
        assert saved.status_code == 201
        reopened = client.get(f"/projects/{saved.json()['id']}").json()
        assert len(reopened["requirements"]) == len(body["requirements"])
        assert len(reopened["test_cases"]) == len(body["test_cases"])
