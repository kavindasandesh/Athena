"""Task 4 tests: offline --replay rebuilds brief from a recorded trace with no network/keys."""

from __future__ import annotations

from pathlib import Path

from typer.testing import CliRunner

from agent.cli import app
from agent.config import AgentConfig
from agent.orchestrator import Orchestrator


def test_replay_rebuilds_exact_brief_without_fixtures_or_inbox(tmp_path: Path) -> None:
    ws_orig = tmp_path / "ws_orig"
    orig_res = Orchestrator(
        config=AgentConfig(
            mock_mode=True,
            workspace_dir=ws_orig,
            inbox_dir=Path("inbox"),
            fixtures_dir=Path("fixtures"),
        )
    ).run(brief_date="2026-11-27")
    orig_brief = Path(orig_res.brief_path).read_text(encoding="utf-8")

    ws_replay = tmp_path / "ws_replay"
    runner = CliRunner()
    res = runner.invoke(
        app,
        [
            "run",
            "--replay",
            orig_res.trace_path,
            "--workspace",
            str(ws_replay),
            "--inbox",
            str(tmp_path / "missing_inbox"),
            "--fixtures",
            str(tmp_path / "missing_fixtures"),
        ],
    )
    assert res.exit_code == 0, res.stdout
    assert "[replayed]" in res.stdout
    replayed_brief = (ws_replay / "briefs" / "2026-11-27.md").read_text(encoding="utf-8")
    assert replayed_brief == orig_brief


def test_committed_sample_replay_trace_works(tmp_path: Path) -> None:
    sample_trace = Path("traces/sample-replay.jsonl")
    assert sample_trace.exists()
    ws = tmp_path / "ws_sample"
    res = CliRunner().invoke(
        app,
        ["run", "--replay", str(sample_trace), "--workspace", str(ws)],
    )
    assert res.exit_code == 0, res.stdout
    assert "[replayed]" in res.stdout
    briefs = list((ws / "briefs").glob("*.md"))
    assert len(briefs) == 1
    brief_text = briefs[0].read_text(encoding="utf-8")
    assert "## New Papers Filed" in brief_text
    assert "## What I could not do" in brief_text
