"""Phase 7 tests: LLM provider selection (mock default, gemini switch)."""

from __future__ import annotations

import pytest

from agent.config import AgentConfig
from agent.llm import GeminiLLM, MockLLM, build_llm_client


def test_build_llm_client_defaults_to_mock() -> None:
    cfg = AgentConfig(mock_mode=False, llm_provider="mock")
    assert isinstance(build_llm_client(cfg), MockLLM)


def test_mock_mode_overrides_gemini_provider() -> None:
    cfg = AgentConfig(mock_mode=True, llm_provider="gemini", gemini_api_key="")
    assert isinstance(build_llm_client(cfg), MockLLM)


def test_gemini_provider_requires_api_key() -> None:
    cfg = AgentConfig(mock_mode=False, llm_provider="gemini", gemini_api_key="")
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        build_llm_client(cfg)


def test_gemini_provider_instantiates_with_key() -> None:
    cfg = AgentConfig(mock_mode=False, llm_provider="gemini", gemini_api_key="dummy-key")
    client = build_llm_client(cfg)
    assert isinstance(client, GeminiLLM)
