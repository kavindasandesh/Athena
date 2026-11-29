"""Task 3 tests: 'What I could not do' section at the end of every brief."""

from __future__ import annotations

from pathlib import Path

from agent.config import AgentConfig
from agent.llm import LLMClient
from agent.orchestrator import Orchestrator


class FakeQuoteLLM(LLMClient):
    """Returns a fabricated claim whose quote is absent from the source."""

    def summarize(self, text: str) -> str:
        return 'CLAIM: Invented benchmark claim. | QUOTE: "nonexistent quote string 12345"'


def test_brief_ends_with_what_i_could_not_do_listing_skipped_and_unverified(
    tmp_path: Path,
) -> None:
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    (fixtures / "arxiv_sample.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom">\n'
        "  <entry>\n"
        "    <id>http://arxiv.org/abs/2611.88888v1</id>\n"
        "    <published>2026-11-26T00:00:00Z</published>\n"
        "    <title>Agent Retrieval Study</title>\n"
        "    <summary>Real abstract text about deterministic retrieval pipelines.</summary>\n"
        "    <author><name>Priya Nair</name></author>\n"
        "  </entry>\n"
        "  <entry>\n"
        "    <id></id>\n"
        "    <title></title>\n"
        "    <summary>Corrupt entry missing id and title.</summary>\n"
        "  </entry>\n"
        "</feed>\n",
        encoding="utf-8",
    )

    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "broken_archive.zip").write_bytes(b"PK\x03\x04fakezip")
    (inbox / "notes_a.txt").write_text("Essay 1 due: 2026-12-10.\n", encoding="utf-8")
    (inbox / "notes_b.txt").write_text("Essay 1 due: 2026-12-12.\n", encoding="utf-8")

    ws = tmp_path / "workspace"
    config = AgentConfig(
        mock_mode=True,
        workspace_dir=ws,
        inbox_dir=inbox,
        fixtures_dir=fixtures,
    )
    res = Orchestrator(config=config, llm=FakeQuoteLLM()).run(brief_date="2026-11-27")
    brief_text = Path(res.brief_path).read_text(encoding="utf-8")

    # Section must be the final section in the brief
    last_heading_idx = brief_text.rfind("\n## ")
    tail_section = brief_text[last_heading_idx:]
    assert tail_section.startswith("\n## What I could not do\n")
    assert "**Skipped input:** `broken_archive.zip`" in tail_section
    assert "**Unverified claim** (`2611.88888`): Invented benchmark claim." in tail_section
    assert "**Corrupt record:** arXiv entry #2 missing required id or title" in tail_section
    assert "**Conflict needing confirmation:** `Essay 1`" in tail_section
    assert "None in this run" not in tail_section


def test_clean_run_writes_none_in_this_run_at_end_of_brief(tmp_path: Path) -> None:
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    (fixtures / "arxiv_sample.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom">\n'
        "  <entry>\n"
        "    <id>http://arxiv.org/abs/2611.55555v1</id>\n"
        "    <published>2026-11-26T00:00:00Z</published>\n"
        "    <title>Clean LLM Reading Study</title>\n"
        "    <summary>Clean abstract sentence for deterministic quote verification.</summary>\n"
        "    <author><name>Sofia Alvarez</name></author>\n"
        "  </entry>\n"
        "</feed>\n",
        encoding="utf-8",
    )

    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "clean_notes.txt").write_text("Lab 2 due: 2026-12-15.\n", encoding="utf-8")

    ws = tmp_path / "workspace"
    config = AgentConfig(
        mock_mode=True,
        workspace_dir=ws,
        inbox_dir=inbox,
        fixtures_dir=fixtures,
    )
    res = Orchestrator(config=config).run(brief_date="2026-11-27")
    brief_text = Path(res.brief_path).read_text(encoding="utf-8")

    last_heading_idx = brief_text.rfind("\n## ")
    tail_section = brief_text[last_heading_idx:]
    assert tail_section.startswith("\n## What I could not do\n")
    assert "None in this run" in tail_section
