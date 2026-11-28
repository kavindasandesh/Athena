"""Configuration management loaded from environment variables and CLI overrides."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field


class AgentConfig(BaseModel):
    """Runtime configuration for the Weekly Reading Brief Agent."""

    llm_provider: str = Field(default="mock")
    gemini_api_key: str = Field(default="")
    topic_keywords: list[str] = Field(
        default_factory=lambda: ["agent", "llm", "reasoning", "retrieval", "reading"]
    )
    rss_feeds: list[str] = Field(default_factory=list)
    mock_mode: bool = Field(default=True)

    workspace_dir: Path = Field(default=Path("workspace"))
    inbox_dir: Path = Field(default=Path("inbox"))
    fixtures_dir: Path = Field(default=Path("fixtures"))

    max_actions_per_run: int = Field(default=50, ge=1)
    max_downloads_per_run: int = Field(default=20, ge=1)
    max_notes_per_run: int = Field(default=20, ge=1)
    allow_note_overwrite: bool = Field(default=False)
    # Demo pacing only: pause before each kill-switch check so a STOP file can land mid-run.
    step_delay_seconds: float = Field(default=0.0, ge=0.0)

    @classmethod
    def from_env(
        cls,
        *,
        mock_mode: bool | None = None,
        workspace_dir: Path | None = None,
        inbox_dir: Path | None = None,
        fixtures_dir: Path | None = None,
    ) -> "AgentConfig":
        """Load configuration from .env and environment variables."""
        load_dotenv(override=False)

        raw_keywords = os.getenv("TOPIC_KEYWORDS", "agent,llm,reasoning,retrieval,reading")
        keywords = [kw.strip().lower() for kw in raw_keywords.split(",") if kw.strip()]

        raw_feeds = os.getenv("RSS_FEEDS", "")
        feeds = [url.strip() for url in raw_feeds.split(",") if url.strip()]

        provider = os.getenv("LLM_PROVIDER", "mock").strip().lower() or "mock"
        effective_mock = mock_mode if mock_mode is not None else (provider == "mock")

        return cls(
            llm_provider=provider,
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            topic_keywords=keywords,
            rss_feeds=feeds,
            mock_mode=effective_mock,
            workspace_dir=workspace_dir or Path("workspace"),
            inbox_dir=inbox_dir or Path("inbox"),
            fixtures_dir=fixtures_dir or Path("fixtures"),
            max_actions_per_run=int(os.getenv("MAX_ACTIONS_PER_RUN", "50")),
            max_downloads_per_run=int(os.getenv("MAX_DOWNLOADS_PER_RUN", "20")),
            max_notes_per_run=int(os.getenv("MAX_NOTES_PER_RUN", "20")),
        )
