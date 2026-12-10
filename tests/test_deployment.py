"""Production configuration fails closed and deployment metadata stays secret-free."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config.settings import Settings


def test_production_settings_require_explicit_cors_and_smtp():
    with pytest.raises(ValidationError, match="CORS_ALLOWED_ORIGINS"):
        Settings(app_env="production")
    configured = Settings(
        app_env="production",
        cors_allowed_origins="https://example.test",
        email_delivery_mode="smtp",
        smtp_host="smtp.example.test",
        smtp_username="mailer",
        smtp_password="test-only-secret",
    )
    assert configured.cors_allowed_origins == "https://example.test"


def test_render_manifest_uses_persistent_database_and_platform_port():
    manifest = Path("render.yaml").read_text(encoding="utf-8")
    dockerfile = Path("Dockerfile").read_text(encoding="utf-8")
    assert "/var/data/tcgen_auth.sqlite3" in manifest
    assert "--port ${PORT:-8000}" in dockerfile
    assert "healthCheckPath: /health" in manifest
    assert "GEMINI_API_KEY" not in manifest
    assert "OPENAI_COMPATIBLE_API_KEY" not in manifest


def test_dockerfile_installs_local_ocr_without_application_secrets():
    dockerfile = Path("Dockerfile").read_text(encoding="utf-8")
    assert "tesseract-ocr" in dockerfile
    assert "TESSERACT_CMD=/usr/bin/tesseract" in dockerfile
    assert "API_KEY" not in dockerfile
