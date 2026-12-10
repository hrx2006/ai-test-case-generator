"""Create the configured LLM backend, or safely return None."""

from __future__ import annotations

import logging

from app.config import Settings, get_settings
from tcgen.ai_layer.base import LLMBackend

logger = logging.getLogger(__name__)


def get_backend(settings: Settings | None = None) -> LLMBackend | None:
    """Build a backend from settings; disabled or incomplete config is non-fatal."""
    settings = settings or get_settings()
    backend_name = settings.ai_backend
    if backend_name == "off":
        logger.warning("AI enhancement is disabled (AI_BACKEND=off).")
        return None
    if backend_name == "gemini":
        if not settings.gemini_api_key:
            logger.warning("Gemini backend requested without GEMINI_API_KEY; continuing without AI.")
            return None
        from tcgen.ai_layer.gemini_backend import GeminiBackend

        return GeminiBackend(settings)
    if backend_name == "ollama":
        if not settings.ollama_url.strip() or not settings.ollama_model.strip():
            logger.warning("Ollama backend configuration is incomplete; continuing without AI.")
            return None
        from tcgen.ai_layer.ollama_backend import OllamaBackend

        return OllamaBackend(settings)
    if backend_name == "openai_compatible":
        if not settings.openai_compatible_api_key:
            logger.warning("OpenAI-compatible backend requested without OPENAI_COMPATIBLE_API_KEY; continuing without AI.")
            return None
        if not settings.openai_compatible_base_url.strip() or not settings.openai_compatible_model.strip():
            logger.warning("OpenAI-compatible backend configuration is incomplete; continuing without AI.")
            return None
        from tcgen.ai_layer.openai_compatible_backend import OpenAICompatibleBackend

        return OpenAICompatibleBackend(settings)
    logger.warning("Unknown AI backend %r; continuing without AI.", backend_name)
    return None
