"""Account registration, password verification, and session isolation tests."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from tcgen.api import auth
from tcgen.api.main import app, settings


@pytest.fixture
def auth_client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "auth_db_path", str(tmp_path / "users.sqlite3"))
    monkeypatch.setattr(auth, "PASSWORD_ITERATIONS", 1_000)
    with TestClient(app) as client:
        yield client


def test_register_login_logout_and_password_hashing(auth_client):
    created = auth_client.post(
        "/auth/register",
        json={"email": "Alex@example.test", "display_name": "Alex Example", "password": "correct horse battery"},
    )

    assert created.status_code == 201
    assert created.json()["email"] == "alex@example.test"
    cookie = created.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert auth_client.get("/auth/me").json()["display_name"] == "Alex Example"

    database = sqlite3.connect(settings.auth_db_path)
    password_hash = database.execute("SELECT password_hash FROM users").fetchone()[0]
    session_token_hash = database.execute("SELECT token_hash FROM sessions").fetchone()[0]
    database.close()
    assert "correct horse battery" not in password_hash
    assert len(session_token_hash) == 64

    auth_client.post("/auth/logout")
    assert auth_client.get("/auth/me").status_code == 401

    logged_in = auth_client.post(
        "/auth/login", json={"email": "alex@example.test", "password": "correct horse battery"}
    )
    assert logged_in.status_code == 200
    assert auth_client.get("/auth/me").status_code == 200


def test_duplicate_registration_and_invalid_login_are_rejected(auth_client):
    payload = {"email": "same@example.test", "display_name": "Same User", "password": "good-password"}
    assert auth_client.post("/auth/register", json=payload).status_code == 201
    duplicate = auth_client.post("/auth/register", json=payload)
    assert duplicate.status_code == 409

    auth_client.post("/auth/logout")
    wrong_password = auth_client.post(
        "/auth/login", json={"email": "same@example.test", "password": "wrong-password"}
    )
    missing_user = auth_client.post(
        "/auth/login", json={"email": "nobody@example.test", "password": "wrong-password"}
    )
    assert wrong_password.status_code == missing_user.status_code == 401
    assert wrong_password.json() == missing_user.json()


def test_registration_validates_email_and_password_length(auth_client):
    bad_email = auth_client.post(
        "/auth/register", json={"email": "not-an-email", "display_name": "User", "password": "good-password"}
    )
    short_password = auth_client.post(
        "/auth/register", json={"email": "user@example.test", "display_name": "User", "password": "short"}
    )
    assert bad_email.status_code == 422
    assert short_password.status_code == 422


def test_users_receive_separate_sessions(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "auth_db_path", str(tmp_path / "shared.sqlite3"))
    monkeypatch.setattr(auth, "PASSWORD_ITERATIONS", 1_000)
    with TestClient(app) as first, TestClient(app) as second:
        first.post(
            "/auth/register",
            json={"email": "first@example.test", "display_name": "First User", "password": "first-password"},
        )
        second.post(
            "/auth/register",
            json={"email": "second@example.test", "display_name": "Second User", "password": "second-password"},
        )
        assert first.get("/auth/me").json()["email"] == "first@example.test"
        assert second.get("/auth/me").json()["email"] == "second@example.test"


def test_generation_requires_a_signed_in_user(auth_client):
    auth_client.post("/auth/logout")
    response = auth_client.post("/generate", files={"file": ("req.txt", b"FR-1: The system must accept email.", "text/plain")})
    assert response.status_code == 401
