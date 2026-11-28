"""CLI entrypoint for the Weekly Reading Brief Agent."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer

from agent.config import AgentConfig
from agent.monitor import LiveMonitor
from agent.orchestrator import Orchestrator

app = typer.Typer(help="Weekly Reading Brief Agent (Agentware 2026)")


@app.callback()
def main() -> None:
    """Weekly Reading Brief Agent CLI."""


@app.command()
def run(
    mock: bool = typer.Option(
        True,
        "--mock/--live",
        help="Run in deterministic mock mode using local fixtures (default: --mock).",
    ),
    date: Optional[str] = typer.Option(
        None,
        "--date",
        help="Override brief date (YYYY-MM-DD).",
    ),
    workspace: Optional[Path] = typer.Option(
        None,
        "--workspace",
        help="Override workspace directory.",
    ),
    inbox: Optional[Path] = typer.Option(
        None,
        "--inbox",
        help="Override inbox directory.",
    ),
    fixtures: Optional[Path] = typer.Option(
        None,
        "--fixtures",
        help="Override fixtures directory.",
    ),
    monitor: bool = typer.Option(
        True,
        "--monitor/--no-monitor",
        help="Show rich live terminal monitor during execution.",
    ),
) -> None:
    """Execute a single reading brief run."""
    config = AgentConfig.from_env(
        mock_mode=mock,
        workspace_dir=workspace,
        inbox_dir=inbox,
        fixtures_dir=fixtures,
    )
    live_monitor = LiveMonitor(
        max_actions=config.max_actions_per_run,
        max_downloads=config.max_downloads_per_run,
        max_notes=config.max_notes_per_run,
        enabled=monitor,
    )
    orchestrator = Orchestrator(config=config, monitor=live_monitor)
    result = orchestrator.run(brief_date=date)
    typer.echo(
        f"Run {result.run_id} [{result.status}] | "
        f"fetched={result.papers_fetched} new={result.papers_new} "
        f"notes={result.notes_written} brief={result.brief_path} trace={result.trace_path}"
    )


if __name__ == "__main__":
    app()
