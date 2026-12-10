"""Generic backend for hosted LLM APIs that implement OpenAI Chat Completions."""

from __future__ import annotations

import requests

from app.config import Settings
from tcgen.ai_layer.base import LLMBackend


class OpenAICompatibleBackend(LLMBackend):
    """Send a chat-completions request to a configurable compatible API endpoint."""

    def __init__(self, settings: Settings) -> None:
        if not settings.openai_compatible_api_key:
            raise ValueError("OPENAI_COMPATIBLE_API_KEY is required.")
        if not settings.openai_compatible_base_url.strip():
            raise ValueError("OPENAI_COMPATIBLE_BASE_URL is required.")
        self._settings = settings

    @property
    def name(self) -> str:
        return "openai_compatible"

    def generate(self, prompt: str) -> str:
        base_url = self._settings.openai_compatible_base_url.rstrip("/")
        endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
        response = requests.post(
            endpoint,
            headers={
                "Authorization": f"Bearer {self._settings.openai_compatible_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self._settings.openai_compatible_model,
                "messages": [
                    {"role": "system", "content": "Follow the user's output format exactly."},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.2,
                "stream": False,
            },
            timeout=(5, self._settings.ai_timeout_seconds),
        )
        response.raise_for_status()
        payload = response.json()
        try:
            content = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ValueError("OpenAI-compatible response did not contain choices[0].message.content.") from exc
        if isinstance(content, str):
            return content
        # Some compatible services return content as a list of text blocks.
        if isinstance(content, list):
            text_parts = [part.get("text", "") for part in content if isinstance(part, dict)]
            return "".join(part for part in text_parts if isinstance(part, str))
        raise ValueError("OpenAI-compatible response content was not text.")
