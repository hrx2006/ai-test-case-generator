"""Typed application settings loaded from environment variables and an optional .env file."""

from functools import lru_cache
import logging
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    """Runtime configuration; secrets are read from the environment, never committed."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_env: Literal["development", "production"] = "development"
    app_name: str = "AI-Based Test Case Generator"
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    auth_db_path: str = "data/tcgen_auth.sqlite3"
    auth_session_ttl_hours: int = Field(default=12, ge=1, le=720)
    auth_login_window_seconds: int = Field(default=900, ge=60, le=86400)
    auth_login_max_attempts: int = Field(default=5, ge=1, le=20)
    auth_reset_window_seconds: int = Field(default=3600, ge=60, le=86400)
    auth_reset_max_attempts: int = Field(default=5, ge=1, le=20)
    auth_reset_ttl_minutes: int = Field(default=30, ge=5, le=1440)
    auth_verification_ttl_hours: int = Field(default=24, ge=1, le=168)
    auth_require_email_verification: bool = False
    email_delivery_mode: Literal["development", "smtp"] = "development"
    smtp_host: str | None = None
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from: str = "no-reply@example.invalid"
    cors_allowed_origins: str = ""

    ai_provider: Literal["off", "gemini", "ollama", "openai_compatible"] = "off"
    ai_backend: Literal["off", "gemini", "ollama", "openai_compatible"] = "off"
    ai_enabled: bool = False
    ai_config_warning: str | None = None
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.0-flash"
    openai_compatible_api_key: str | None = None
    openai_compatible_base_url: str = "https://api.openai.com/v1"
    openai_compatible_model: str = "gpt-4o-mini"
    ollama_base_url: str = "http://localhost:11434"
    ollama_url: str | None = None
    ollama_model: str = "llama3.2"
    ai_timeout_seconds: int = Field(default=45, ge=1, le=300)
    ai_max_retries: int = Field(default=2, ge=0, le=10)

    deduplication_threshold: float = Field(default=0.88, ge=0.0, le=1.0)
    similarity_threshold: float = Field(default=0.90, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def disable_provider_when_ai_is_off(self) -> "Settings":
        """Support AI_BACKEND and the legacy AI_PROVIDER/A_ENABLED settings together."""
        if self.ollama_url is None:
            self.ollama_url = self.ollama_base_url
        else:
            self.ollama_base_url = self.ollama_url
        if self.ai_backend != "off":
            self.ai_provider = self.ai_backend
            self.ai_enabled = True
            missing_key = (
                self.ai_backend == "gemini" and not self.gemini_api_key
            ) or (
                self.ai_backend == "openai_compatible" and not self.openai_compatible_api_key
            )
            if missing_key:
                missing_name = "GEMINI_API_KEY" if self.ai_backend == "gemini" else "OPENAI_COMPATIBLE_API_KEY"
                self.ai_config_warning = f"AI_BACKEND={self.ai_backend} but {missing_name} is missing; AI enhancement is disabled."
                logger.warning(self.ai_config_warning)
                self.ai_backend = "off"
                self.ai_provider = "off"
                self.ai_enabled = False
            return self
        if not self.ai_enabled:
            self.ai_provider = "off"
            self.ai_backend = "off"
        else:
            self.ai_backend = self.ai_provider
        if self.ai_backend == "gemini" and not self.gemini_api_key:
            raise ValueError("GEMINI_API_KEY is required when AI_PROVIDER=gemini and AI_ENABLED=true")
        if self.ai_backend == "openai_compatible" and not self.openai_compatible_api_key:
            raise ValueError("OPENAI_COMPATIBLE_API_KEY is required when AI_PROVIDER=openai_compatible and AI_ENABLED=true")
        return self

    @model_validator(mode="after")
    def validate_production_security(self) -> "Settings":
        """Fail closed for the settings that are unsafe to infer in production."""
        if self.app_env != "production":
            return self
        if not self.cors_allowed_origins.strip():
            raise ValueError("CORS_ALLOWED_ORIGINS must be set in production.")
        if self.email_delivery_mode != "smtp":
            raise ValueError("EMAIL_DELIVERY_MODE=smtp is required in production.")
        missing_smtp = [
            name for name, value in (
                ("SMTP_HOST", self.smtp_host),
                ("SMTP_USERNAME", self.smtp_username),
                ("SMTP_PASSWORD", self.smtp_password),
            ) if not value
        ]
        if missing_smtp:
            raise ValueError(f"Production SMTP configuration is incomplete: {', '.join(missing_smtp)}")
        if self.auth_require_email_verification and self.email_delivery_mode != "smtp":
            raise ValueError("Mandatory email verification requires SMTP delivery.")
        return self

@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached settings instance for use across application modules."""
    return Settings()
