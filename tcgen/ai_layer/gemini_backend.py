"""Gemini REST API backend using the API key from application settings."""

from __future__ import annotations

import requests

from app.config import Settings
from tcgen.ai_layer.base import LLMBackend


class GeminiBackend(LLMBackend):
    """Call Google's generateContent REST endpoint."""

    def __init__(self, settings: Settings) -> None:
        if not settings.gemini_api_key:
            raise ValueError("GEMINI_API_KEY is required for Gemini.")
        self._settings = settings

    @property
    def name(self) -> str:
        return "gemini"

    def generate(self, prompt: str) -> str:
        url = "https://generativelanguage.googleapis.com/v1beta/models/" + f"{self._settings.gemini_model}:generateContent"
        response = requests.post(
            url,
            params={"key": self._settings.gemini_api_key},
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
            },
            timeout=(5, self._settings.ai_timeout_seconds),
        )
        response.raise_for_status()
        payload = response.json()
        try:
            return payload["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ValueError("Gemini response did not contain generated text.") from exc
