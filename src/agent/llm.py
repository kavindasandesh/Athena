"""LLM client interface and deterministic MockLLM implementation."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod


class LLMClient(ABC):
    """Abstract interface for abstract summarization."""

    @abstractmethod
    def summarize(self, text: str) -> str:
        """Return a concise summary of the given abstract text."""


class MockLLM(LLMClient):
    """Deterministic offline summarizer requiring no API keys or network."""

    def summarize(self, text: str) -> str:
        cleaned = re.sub(r"\s+", " ", text).strip()
        if not cleaned:
            return "No abstract provided."
        sentences = re.split(r"(?<=[.!?])\s+", cleaned)
        summary = " ".join(sentences[:2]).strip()
        if len(summary) > 260:
            summary = summary[:257].rstrip() + "..."
        return summary
