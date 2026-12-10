"""Ollama local HTTP backend."""

from __future__ import annotations

import requests

from app.config import Settings
from tcgen.ai_layer.base import LLMBackend


class OllamaBackend(LLMBackend):
    """Call the local Ollama /api/generate endpoint without streaming."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @property
    def name(self) -> str:
        return "ollama"

    def generate(self, prompt: str) -> str:
        response = requests.post(
            f"{self._settings.ollama_url.rstrip('/')}/api/generate",
            json={"model": self._settings.ollama_model, "prompt": prompt, "stream": False, "format": "json"},
            timeout=(5, self._settings.ai_timeout_seconds),
        )
        response.raise_for_status()
        payload = response.json()
        generated = payload.get("response")
        if not isinstance(generated, str):
            raise ValueError("Ollama response did not contain a 'response' string.")
        return generated
