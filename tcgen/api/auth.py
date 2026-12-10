"""Small SQLite-backed account and opaque session-cookie service.

Passwords are PBKDF2-HMAC-SHA256 hashed; raw session tokens are never stored.
This is suitable for a local college project. Public deployments still need
HTTPS, configured email delivery, backups, and an operational database strategy.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any

PASSWORD_ITERATIONS = 600_000
SESSION_BYTES = 32
TOKEN_BYTES = 32
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_MAX_ATTEMPTS = 5
RESET_WINDOW_SECONDS = 60 * 60
RESET_MAX_ATTEMPTS = 5


def connect_database(database_path: str | Path) -> sqlite3.Connection:
    """Open a SQLite connection with row access and foreign-key enforcement enabled."""
    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


_connect = connect_database


def initialize_database(database_path: str | Path) -> None:
    """Create account, session, and project tables safely if they do not already exist."""
    with connect_database(database_path) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                display_name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                email_verified INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_sessions_expiry ON sessions(expires_at);
            CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                source_filename TEXT NOT NULL DEFAULT '',
                requirements_json TEXT NOT NULL,
                test_cases_json TEXT NOT NULL,
                flagged_requirements_json TEXT NOT NULL,
                ai_stats_json TEXT NOT NULL,
                coverage_report_json TEXT NOT NULL,
                traceability_json TEXT NOT NULL,
                warnings_json TEXT NOT NULL,
                metadata_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_projects_user_updated
                ON projects(user_id, updated_at DESC, id DESC);
            CREATE INDEX IF NOT EXISTS idx_projects_user_created
                ON projects(user_id, created_at DESC, id DESC);
            CREATE TABLE IF NOT EXISTS evaluation_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                dataset_key TEXT NOT NULL,
                dataset_name TEXT NOT NULL,
                dataset_version TEXT NOT NULL,
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_evaluation_runs_user_created
                ON evaluation_runs(user_id, created_at DESC, id DESC);
            CREATE TABLE IF NOT EXISTS auth_tokens (
                token_hash TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                purpose TEXT NOT NULL CHECK (purpose IN ('password_reset', 'email_verification')),
                expires_at INTEGER NOT NULL,
                used_at INTEGER
            );
            CREATE INDEX IF NOT EXISTS idx_auth_tokens_user_purpose
                ON auth_tokens(user_id, purpose, expires_at);
            CREATE TABLE IF NOT EXISTS auth_rate_limits (
                key TEXT PRIMARY KEY,
                failures INTEGER NOT NULL,
                window_started_at INTEGER NOT NULL,
                updated_at INTEGER NOT NULL
            );
            """
        )
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(users)").fetchall()}
        if "role" not in columns:
            connection.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user'")
        if "email_verified" not in columns:
            connection.execute("ALTER TABLE users ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 1")


def create_user(database_path: str | Path, email: str, display_name: str, password: str) -> dict[str, Any]:
    """Register an account, returning only fields safe for the browser."""
    initialize_database(database_path)
    now = int(time.time())
    try:
        with _connect(database_path) as connection:
            cursor = connection.execute(
                "INSERT INTO users(email, display_name, password_hash, created_at) VALUES (?, ?, ?, ?)",
                (email.casefold().strip(), display_name.strip(), _hash_password(password), now),
            )
            row = connection.execute(
                "SELECT id, email, display_name, created_at, role, email_verified FROM users WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
    except sqlite3.IntegrityError as exc:
        raise ValueError("An account with that email already exists.") from exc
    return _public_user(row)


def authenticate_user(database_path: str | Path, email: str, password: str) -> dict[str, Any] | None:
    """Verify credentials without disclosing whether an email is registered."""
    initialize_database(database_path)
    with _connect(database_path) as connection:
        row = connection.execute(
            "SELECT id, email, display_name, created_at, password_hash, role, email_verified FROM users WHERE email = ? COLLATE NOCASE",
            (email.casefold().strip(),),
        ).fetchone()
    password_hash = row["password_hash"] if row is not None else _dummy_password_hash()
    if not _verify_password(password, password_hash):
        return None
    return _public_user(row)


def create_session(database_path: str | Path, user_id: int, ttl_seconds: int) -> str:
    """Create a random cookie token and store only its SHA-256 digest."""
    initialize_database(database_path)
    token = secrets.token_urlsafe(SESSION_BYTES)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now = int(time.time())
    with _connect(database_path) as connection:
        connection.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        connection.execute(
            "INSERT INTO sessions(token_hash, user_id, expires_at) VALUES (?, ?, ?)",
            (token_hash, user_id, now + ttl_seconds),
        )
    return token


def get_session_user(database_path: str | Path, token: str | None) -> dict[str, Any] | None:
    """Return the user for a valid, unexpired opaque session token."""
    if not token:
        return None
    initialize_database(database_path)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now = int(time.time())
    with _connect(database_path) as connection:
        row = connection.execute(
            """SELECT users.id, users.email, users.display_name, users.created_at,
                      users.role, users.email_verified
               FROM sessions JOIN users ON users.id = sessions.user_id
               WHERE sessions.token_hash = ? AND sessions.expires_at > ?""",
            (token_hash, now),
        ).fetchone()
        connection.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
    return _public_user(row) if row is not None else None


def delete_session(database_path: str | Path, token: str | None) -> None:
    """Revoke a session by its token digest."""
    if not token:
        return
    initialize_database(database_path)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with _connect(database_path) as connection:
        connection.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))


def revoke_user_sessions(database_path: str | Path, user_id: int) -> None:
    initialize_database(database_path)
    with connect_database(database_path) as connection:
        connection.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))


def create_auth_token(database_path: str | Path, user_id: int, purpose: str, ttl_seconds: int) -> str:
    if purpose not in {"password_reset", "email_verification"}:
        raise ValueError("Unsupported authentication token purpose.")
    initialize_database(database_path)
    raw_token = secrets.token_urlsafe(TOKEN_BYTES)
    now = int(time.time())
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    with connect_database(database_path) as connection:
        connection.execute("DELETE FROM auth_tokens WHERE user_id = ? AND purpose = ?", (user_id, purpose))
        connection.execute(
            "INSERT INTO auth_tokens(token_hash, user_id, purpose, expires_at) VALUES (?, ?, ?, ?)",
            (token_hash, user_id, purpose, now + ttl_seconds),
        )
    return raw_token


def consume_auth_token(database_path: str | Path, raw_token: str, purpose: str) -> int | None:
    if not raw_token or purpose not in {"password_reset", "email_verification"}:
        return None
    initialize_database(database_path)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    now = int(time.time())
    with connect_database(database_path) as connection:
        row = connection.execute(
            "SELECT user_id FROM auth_tokens WHERE token_hash = ? AND purpose = ? AND expires_at > ? AND used_at IS NULL",
            (token_hash, purpose, now),
        ).fetchone()
        if row is None:
            return None
        connection.execute("UPDATE auth_tokens SET used_at = ? WHERE token_hash = ?", (now, token_hash))
    return int(row["user_id"])


def rate_limit_status(database_path: str | Path, key: str, max_attempts: int, window_seconds: int) -> int:
    initialize_database(database_path)
    now = int(time.time())
    with connect_database(database_path) as connection:
        row = connection.execute("SELECT failures, window_started_at FROM auth_rate_limits WHERE key = ?", (key,)).fetchone()
    if row is None or now - int(row["window_started_at"]) >= window_seconds:
        return 0
    return int(row["failures"]) if int(row["failures"]) >= max_attempts else 0


def record_rate_limit_failure(database_path: str | Path, key: str, window_seconds: int) -> None:
    initialize_database(database_path)
    now = int(time.time())
    with connect_database(database_path) as connection:
        row = connection.execute("SELECT failures, window_started_at FROM auth_rate_limits WHERE key = ?", (key,)).fetchone()
        if row is None or now - int(row["window_started_at"]) >= window_seconds:
            connection.execute("INSERT OR REPLACE INTO auth_rate_limits(key, failures, window_started_at, updated_at) VALUES (?, ?, ?, ?)", (key, 1, now, now))
        else:
            connection.execute("UPDATE auth_rate_limits SET failures = failures + 1, updated_at = ? WHERE key = ?", (now, key))


def clear_rate_limit(database_path: str | Path, key: str) -> None:
    initialize_database(database_path)
    with connect_database(database_path) as connection:
        connection.execute("DELETE FROM auth_rate_limits WHERE key = ?", (key,))


def get_user_by_email(database_path: str | Path, email: str) -> dict[str, Any] | None:
    initialize_database(database_path)
    with connect_database(database_path) as connection:
        row = connection.execute(
            "SELECT id, email, display_name, created_at, role, email_verified FROM users WHERE email = ? COLLATE NOCASE",
            (email.casefold().strip(),),
        ).fetchone()
    return _public_user(row) if row is not None else None


def set_user_password(database_path: str | Path, user_id: int, password: str) -> None:
    initialize_database(database_path)
    with connect_database(database_path) as connection:
        connection.execute("UPDATE users SET password_hash = ? WHERE id = ?", (_hash_password(password), user_id))


def mark_email_verified(database_path: str | Path, user_id: int) -> None:
    initialize_database(database_path)
    with connect_database(database_path) as connection:
        connection.execute("UPDATE users SET email_verified = 1 WHERE id = ?", (user_id,))


def set_email_verified(database_path: str | Path, user_id: int, verified: bool) -> None:
    initialize_database(database_path)
    with connect_database(database_path) as connection:
        connection.execute("UPDATE users SET email_verified = ? WHERE id = ?", (1 if verified else 0, user_id))


def _hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS)
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt.hex()}${digest.hex()}"


def _dummy_password_hash() -> str:
    salt = bytes.fromhex("00" * 16)
    digest = hashlib.pbkdf2_hmac("sha256", b"invalid-login-password", salt, PASSWORD_ITERATIONS)
    return f"pbkdf2_sha256${PASSWORD_ITERATIONS}${salt.hex()}${digest.hex()}"


def _verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations_text, salt_text, digest_text = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_text), int(iterations_text)
        )
        return hmac.compare_digest(digest.hex(), digest_text)
    except (ValueError, TypeError):
        return False


def _public_user(row: sqlite3.Row | None) -> dict[str, Any]:
    if row is None:
        raise ValueError("User record is missing.")
    return {
        "id": int(row["id"]),
        "email": str(row["email"]),
        "display_name": str(row["display_name"]),
        "created_at": int(row["created_at"]),
        "role": str(row["role"]),
        "email_verified": bool(row["email_verified"]),
    }
