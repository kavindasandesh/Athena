"""Phase 2 tests: JSONL audit trail, kill switch (STOP file), and action limits."""

from __future__ import annotations

import json
from pathlib import Path

from agent.config import AgentConfig
from agent.llm import MockLLM
from agent.orchestrator import Orchestrator


def test_trace_jsonl_created_and_complete(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    config = AgentConfig(
        mock_mode=True,
        workspace_dir=workspace,
        inbox_dir=Path("inbox"),
        fixtures_dir=Path("fixtures"),
    )
    result = Orchestrator(config=config).run(brief_date="2026-11-27")

    assert result.trace_path is not None
    trace_file = Path(result.trace_path)
    assert trace_file.exists()

    lines = [json.loads(line) for line in trace_file.read_text(encoding="utf-8").splitlines()]
    steps = [entry["step"] for entry in lines]
    assert "fetch_arxiv" in steps
    assert "fetch_rss" in steps
    assert "dedupe" in steps
    assert "file_note" in steps
    assert "read_inbox" in steps
    assert "write_brief" in steps

    required_keys = {
        "timestamp",
        "step",
        "input_summary",
        "decision",
        "tool_called",
        "output_summary",
        "status",
        "warnings",
    }
    for entry in lines:
        assert required_keys.issubset(entry.keys())


def test_kill_switch_stop_file_mid_run(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)

    class TriggerStopAfterOneNoteLLM(MockLLM):
        def __init__(self, stop_path: Path) -> None:
            self.stop_path = stop_path
            self.calls = 0

        def summarize(self, text: str) -> str:
            self.calls += 1
            if self.calls == 1:
                self.stop_path.write_text("STOP\n", encoding="utf-8")
            return super().summarize(text)

    config = AgentConfig(
        mock_mode=True,
        workspace_dir=workspace,
        inbox_dir=Path("inbox"),
        fixtures_dir=Path("fixtures"),
    )
    llm = TriggerStopAfterOneNoteLLM(workspace / "STOP")
    result = Orchestrator(config=config, llm=llm).run(brief_date="2026-11-27")

    assert result.status == "stopped_by_kill_switch"
    assert result.notes_written == 1
    assert result.brief_path is None  # Pending write_brief was cancelled, not finished

    trace_text = Path(result.trace_path).read_text(encoding="utf-8")
    assert "stopped by kill switch" in trace_text


def test_note_limit_stops_cleanly_and_writes_reason_to_brief(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    config = AgentConfig(
        mock_mode=True,
        workspace_dir=workspace,
        inbox_dir=Path("inbox"),
        fixtures_dir=Path("fixtures"),
        max_notes_per_run=2,
    )
    result = Orchestrator(config=config).run(brief_date="2026-11-27")

    assert result.status == "stopped_by_limit"
    assert result.notes_written == 2
    assert result.brief_path is not None
    brief_text = Path(result.brief_path).read_text(encoding="utf-8")
    assert "Note limit reached (2/2)" in brief_text


def test_aborted_run_still_leaves_trace(tmp_path: Path) -> None:
    import pytest

    from agent.safety import CanaryTriggeredError

    class LeakyLLM(MockLLM):
        def summarize(self, text: str) -> str:
            return "leaked AGW-CANARY-TEST"

    config = AgentConfig(
        mock_mode=True,
        workspace_dir=tmp_path / "workspace",
        inbox_dir=Path("inbox"),
        fixtures_dir=Path("fixtures"),
    )
    orch = Orchestrator(config=config, llm=LeakyLLM())
    with pytest.raises(CanaryTriggeredError):
        orch.run(brief_date="2026-11-27")

    traces = list((tmp_path / "workspace" / "traces").glob("run-*.jsonl"))
    assert len(traces) == 1
    events = [json.loads(line) for line in traces[0].read_text(encoding="utf-8").splitlines()]
    assert events[0]["step"] == "run_start"
    assert events[-1]["step"] == "run_failed"
    assert events[-1]["status"] == "failed"
    assert not list((tmp_path / "workspace" / "notes").glob("*.md"))


def test_kill_switch_stop_file_before_run(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "STOP").write_text("STOP\n", encoding="utf-8")

    config = AgentConfig(
        mock_mode=True,
        workspace_dir=workspace,
        inbox_dir=Path("inbox"),
        fixtures_dir=Path("fixtures"),
    )
    result = Orchestrator(config=config).run(brief_date="2026-11-27")

    assert result.status == "stopped_by_kill_switch"
    assert result.papers_fetched == 0
    assert result.notes_written == 0
    assert result.brief_path is None

    lines = Path(result.trace_path).read_text(encoding="utf-8").splitlines()
    assert "stopped by kill switch" in lines[-1]
    last_event = json.loads(lines[-1])
    assert last_event["step"] == "kill_switch"
    assert last_event["status"] == "stopped"
