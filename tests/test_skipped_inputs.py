"""Task 1 tests: unsupported inbox inputs are logged in trace and listed in brief."""

from __future__ import annotations

import json
from pathlib import Path

from agent.config import AgentConfig
from agent.orchestrator import Orchestrator


def test_unsupported_inbox_file_logged_in_trace_and_brief(tmp_path: Path) -> None:
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "valid_note.txt").write_text("Problem Set 1 due: 2026-12-10.\n", encoding="utf-8")
    (inbox / "slides_deck.pdf").write_bytes(b"%PDF-1.7 fake binary")
    (inbox / "reading_export.json").write_text('{"items": []}', encoding="utf-8")

    workspace = tmp_path / "workspace"
    config = AgentConfig(
        mock_mode=True,
        workspace_dir=workspace,
        inbox_dir=inbox,
        fixtures_dir=Path("fixtures"),
    )

    result = Orchestrator(config=config).run(brief_date="2026-11-27")
    assert result.status == "completed"
    assert result.deadlines_found == 1

    trace_events = [
        json.loads(line)
        for line in Path(result.trace_path).read_text(encoding="utf-8").splitlines()
    ]
    skipped_events = [ev for ev in trace_events if ev["status"] == "skipped"]
    assert len(skipped_events) == 2
    assert any(
        "slides_deck.pdf" in ev["input_summary"] and "unsupported format" in ev["decision"]
        for ev in skipped_events
    )
    assert any(
        "reading_export.json" in ev["input_summary"] and "unsupported format" in ev["decision"]
        for ev in skipped_events
    )

    brief_text = Path(result.brief_path).read_text(encoding="utf-8")
    assert "## Skipped inputs" in brief_text
    assert "`slides_deck.pdf`" in brief_text
    assert "`reading_export.json`" in brief_text
    assert "unsupported format" in brief_text
