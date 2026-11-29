"""Phase 1 tests: core loop, reader, SQLite dedupe, note writer, and brief writer."""

from __future__ import annotations

from pathlib import Path

from agent.config import AgentConfig
from agent.orchestrator import Orchestrator


def test_core_loop_end_to_end_and_dedupe(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    config = AgentConfig(
        mock_mode=True,
        workspace_dir=workspace,
        inbox_dir=Path("inbox"),
        fixtures_dir=Path("fixtures"),
        topic_keywords=["agent", "llm", "reasoning", "retrieval", "reading"],
    )

    orch = Orchestrator(config=config)
    first = orch.run(brief_date="2026-11-27")

    assert first.status == "completed"
    # 3 matching arXiv + 1 unique matching RSS (1 seismic filtered, 1 RSS duplicate of arXiv)
    assert first.papers_fetched == 4
    assert first.papers_new == 4
    assert first.notes_written == 4
    assert first.brief_path is not None
    assert Path(first.brief_path).exists()
    assert (workspace / "notes" / "2611.01001.md").exists()
    assert not (workspace / "notes" / "2611.01004.md").exists()

    # Second run should deduplicate all 4 papers against SQLite
    second = orch.run(brief_date="2026-11-27")
    assert second.papers_fetched == 4
    assert second.papers_new == 0
    assert second.notes_written == 0
    brief_text = Path(second.brief_path).read_text(encoding="utf-8")
    assert "Deduplicated / already in library: 4" in brief_text


def test_same_day_rerun_never_overwrites_brief(tmp_path: Path) -> None:
    config = AgentConfig(
        mock_mode=True,
        workspace_dir=tmp_path / "workspace",
        inbox_dir=Path("inbox"),
        fixtures_dir=Path("fixtures"),
    )
    orch = Orchestrator(config=config)
    first = orch.run(brief_date="2026-11-27")
    first_text = Path(first.brief_path).read_text(encoding="utf-8")
    second = orch.run(brief_date="2026-11-27")

    assert Path(first.brief_path).name == "2026-11-27.md"
    assert Path(second.brief_path).name == "2026-11-27-2.md"
    assert Path(first.brief_path).read_text(encoding="utf-8") == first_text
    assert "Bounded Autonomy" in first_text


def test_rss_rfc822_pubdate_parsed_in_full_and_fallback_untruncated(tmp_path: Path) -> None:
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    (fixtures / "rss_sample.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0"><channel><title>Feed</title>\n'
        "<item><title>Agent Study One</title><link>https://example.org/1</link>"
        "<guid>id-1</guid><pubDate>Thu, 26 Nov 2026 14:00:00 GMT</pubDate>"
        "<description>LLM agent abstract.</description></item>\n"
        "<item><title>Agent Study Two</title><link>https://example.org/2</link>"
        "<guid>id-2</guid><pubDate>Custom Unparsed Date String 2026-Winter</pubDate>"
        "<description>Reasoning abstract.</description></item>\n"
        "</channel></rss>\n",
        encoding="utf-8",
    )

    workspace = tmp_path / "workspace"
    config = AgentConfig(
        mock_mode=True,
        workspace_dir=workspace,
        inbox_dir=tmp_path / "empty_inbox",
        fixtures_dir=fixtures,
    )
    res = Orchestrator(config=config).run(brief_date="2026-11-27")
    brief_text = Path(res.brief_path).read_text(encoding="utf-8")

    assert "2026-11-26 14:00 UTC" in brief_text
    assert "Thu, 26 No" not in brief_text
    assert "Custom Unparsed Date String 2026-Winter" in brief_text
