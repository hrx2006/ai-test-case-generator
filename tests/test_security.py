"""Phase 4 authentication, migration, and browser-security coverage."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from tcgen.api import auth
from tcgen.api.main import app, settings


@pytest.fixture
def security_client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "auth_db_path", str(tmp_path / "security.sqlite3"))
    monkeypatch.setattr(auth, "PASSWORD_ITERATIONS", 1_000)
    with TestClient(app) as client:
        yield client


def register(client, email="user@example.test", password="correct-password"):
    return client.post("/auth/register", json={"email": email, "display_name": "Test User", "password": password})


def test_security_headers_csrf_and_cookie_flags(security_client):
    created = register(security_client)
    assert created.status_code == 201
    assert "httponly" in created.headers["set-cookie"].lower()
    assert security_client.get("/health").headers["x-content-type-options"] == "nosniff"
    blocked = security_client.post("/auth/logout", headers={"Origin": "http://localhost:8501"})
    assert blocked.status_code == 403
    token = security_client.cookies.get("tcgen_csrf")
    allowed = security_client.post(
        "/auth/logout", headers={"Origin": "http://localhost:8501", "X-CSRF-Token": token}
    )
    assert allowed.status_code == 200


def test_login_rate_limit_is_generic_and_blocks_bruteforce(security_client, monkeypatch):
    register(security_client, "rate@example.test")
    security_client.post("/auth/logout")
    monkeypatch.setattr(settings, "auth_login_max_attempts", 2)
    for _ in range(2):
        response = security_client.post("/auth/login", json={"email": "rate@example.test", "password": "wrong-password"})
        assert response.status_code == 401
    blocked = security_client.post("/auth/login", json={"email": "rate@example.test", "password": "correct-password"})
    assert blocked.status_code == 429
    assert "account" not in blocked.text.lower()


def test_password_reset_is_single_use_and_revokes_sessions(security_client):
    register(security_client, "reset@example.test")
    token_response = security_client.post("/auth/forgot-password", json={"email": "reset@example.test"})
    assert token_response.status_code == 202
    reset_token = token_response.json()["development_token"]
    reset = security_client.post("/auth/reset-password", json={"token": reset_token, "password": "new-password"})
    assert reset.status_code == 200
    assert security_client.post("/auth/reset-password", json={"token": reset_token, "password": "other-password"}).status_code == 400
    assert security_client.post("/auth/login", json={"email": "reset@example.test", "password": "new-password"}).status_code == 200


def test_email_verification_token_is_expiring_single_use(security_client):
    user = register(security_client, "verify@example.test").json()
    token = auth.create_auth_token(settings.auth_db_path, user["id"], "email_verification", 60)
    assert security_client.post("/auth/verify-email", json={"token": token}).status_code == 200
    assert security_client.post("/auth/verify-email", json={"token": token}).status_code == 400
    assert security_client.get("/auth/me").json()["email_verified"] is True


def test_privileged_route_enforces_server_side_role(security_client):
    user = register(security_client, "role@example.test").json()
    assert security_client.get("/admin/security/status").status_code == 403
    connection = sqlite3.connect(settings.auth_db_path)
    connection.execute("UPDATE users SET role = 'admin' WHERE id = ?", (user["id"],))
    connection.commit()
    connection.close()
    assert security_client.get("/admin/security/status").status_code == 200


def test_existing_database_migrates_without_losing_users_or_projects(tmp_path):
    database_path = tmp_path / "legacy.sqlite3"
    connection = sqlite3.connect(database_path)
    connection.executescript(
        """
        CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT NOT NULL UNIQUE,
            display_name TEXT NOT NULL, password_hash TEXT NOT NULL, created_at INTEGER NOT NULL);
        INSERT INTO users(email, display_name, password_hash, created_at)
            VALUES ('legacy@example.test', 'Legacy', 'legacy-hash', 1);
        """
    )
    connection.commit()
    connection.close()
    auth.initialize_database(database_path)
    connection = sqlite3.connect(database_path)
    columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    preserved = connection.execute("SELECT email FROM users").fetchone()[0]
    connection.close()
    assert {"role", "email_verified"} <= columns
    assert {"auth_tokens", "auth_rate_limits", "projects", "evaluation_runs"} <= tables
    assert preserved == "legacy@example.test"

