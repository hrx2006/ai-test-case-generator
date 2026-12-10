"""Backend interface shared by remote and local language model providers."""

from __future__ import annotations

from abc import ABC, abstractmethod


class LLMBackend(ABC):
    """Synchronous interface: prompt in, generated text out."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Stable backend identifier used in logs and statistics."""
        raise NotImplementedError

    @abstractmethod
    def generate(self, prompt: str) -> str:
        """Generate a text completion for the supplied prompt."""
        raise NotImplementedError
