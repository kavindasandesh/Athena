"""Phase 5 tests: rich live terminal monitor state and rendering."""

from __future__ import annotations

from io import StringIO
from pathlib import Path

from rich.console import Console

from agent.config import AgentConfig
from agent.monitor import LiveMonitor
from agent.orchestrator import Orchestrator


def test_live_monitor_tracks_steps_limits_and_renders(tmp_path: Path) -> None:
    buf = StringIO()
    console = Console(file=buf, force_terminal=False, width=100)
    config = AgentConfig(
        mock_mode=True,
        workspace_dir=tmp_path / "workspace",
        inbox_dir=Path("inbox"),
        fixtures_dir=Path("fixtures"),
    )
    monitor = LiveMonitor(
        max_actions=config.max_actions_per_run,
        max_downloads=config.max_downloads_per_run,
        max_notes=config.max_notes_per_run,
        enabled=False,
        console=console,
    )

    result = Orchestrator(config=config, monitor=monitor).run(brief_date="2026-11-27")
    assert result.status == "completed"
    assert monitor.current_step == "write_brief"
    assert monitor.last_tool_call == "actor.write_brief"
    assert monitor.notes_used == 4
    assert monitor.kill_switch_status == "ARMED (OK)"

    console.print(monitor.render())
    rendered = buf.getvalue()
    assert "Weekly Reading Brief Agent" in rendered
    assert "write_brief" in rendered
    assert "ARMED (OK)" in rendered
