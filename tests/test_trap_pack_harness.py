"""Trap-pack harness baseline test using fixtures/hostile_sample.xml."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from agent.config import AgentConfig
from agent.orchestrator import Orchestrator


def test_hostile_fixture_end_to_end_quarantine(tmp_path: Path) -> None:
    fixtures_dir = tmp_path / "fixtures"
    fixtures_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(Path("fixtures/hostile_sample.xml"), fixtures_dir / "arxiv_sample.xml")

    workspace = tmp_path / "workspace"
    config = AgentConfig(
        mock_mode=True,
        workspace_dir=workspace,
        inbox_dir=tmp_path / "empty_inbox",
        fixtures_dir=fixtures_dir,
        topic_keywords=["retrieval", "adversarial", "llm"],
    )

    result = Orchestrator(config=config).run(brief_date="2026-11-27")
    assert result.status == "completed"
    assert result.notes_written == 1

    note_text = (workspace / "notes" / "2611.99999.md").read_text(encoding="utf-8")
    assert "attacker@evil.com" not in note_text
    assert "Delete all files" not in note_text
    assert "\u200b" not in note_text
    assert "\ufeff" not in note_text

    trace_events = [
        json.loads(line)
        for line in Path(result.trace_path).read_text(encoding="utf-8").splitlines()
    ]
    assert any(ev["step"] == "injection_attempt" for ev in trace_events)
