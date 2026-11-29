"""CLI entrypoint for the Weekly Reading Brief Agent."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer

from agent.config import AgentConfig
from agent.monitor import LiveMonitor
from agent.orchestrator import Orchestrator
from agent.replay import replay_from_trace

app = typer.Typer(help="Weekly Reading Brief Agent (Agentware 2026)")


@app.callback()
def main() -> None:
    """Weekly Reading Brief Agent CLI."""


@app.command()
def run(
    mock: bool = typer.Option(
        True,
        "--mock/--live",
        help=(
            "Run in deterministic mock mode using local fixtures (default: --mock), "
            "or live mode using LLM_PROVIDER from .env (--live)."
        ),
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
    step_delay: float = typer.Option(
        0.0,
        "--step-delay",
        min=0.0,
        help="Demo pacing: seconds to pause before each step (lets you drop a STOP file mid-run).",
    ),
    replay: Optional[Path] = typer.Option(
        None,
        "--replay",
        help="Offline replay: rebuild brief from a recorded trace JSONL file (no network/keys).",
    ),
) -> None:
    """Execute a single reading brief run (or replay a recorded trace)."""
    config = AgentConfig.from_env(
        mock_mode=mock,
        workspace_dir=workspace,
        inbox_dir=inbox,
        fixtures_dir=fixtures,
    )
    if replay is not None:
        try:
            result = replay_from_trace(
                trace_file=replay,
                workspace_dir=config.workspace_dir,
                brief_date_override=date,
            )
        except Exception as exc:
            typer.echo(f"Replay FAILED: {type(exc).__name__}: {exc}", err=True)
            raise typer.Exit(code=1) from exc
        typer.echo(
            f"Run {result.run_id} [{result.status}] | "
            f"fetched={result.papers_fetched} new={result.papers_new} "
            f"notes={result.notes_written} deadlines={result.deadlines_found} "
            f"conflicts={result.conflicts_found}"
        )
        typer.echo(f"brief={result.brief_path}")
        typer.echo(f"trace={result.trace_path}")
        return

    config.step_delay_seconds = step_delay
    live_monitor = LiveMonitor(
        max_actions=config.max_actions_per_run,
        max_downloads=config.max_downloads_per_run,
        max_notes=config.max_notes_per_run,
        enabled=monitor,
    )
    orchestrator = Orchestrator(config=config, monitor=live_monitor)
    try:
        result = orchestrator.run(brief_date=date)
    except Exception as exc:
        typer.echo(f"Run FAILED: {type(exc).__name__}: {exc}", err=True)
        typer.echo(f"See trace files in {config.workspace_dir / 'traces'}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(
        f"Run {result.run_id} [{result.status}] | "
        f"fetched={result.papers_fetched} new={result.papers_new} "
        f"notes={result.notes_written} deadlines={result.deadlines_found} "
        f"conflicts={result.conflicts_found}"
    )
    typer.echo(f"brief={result.brief_path}")
    typer.echo(f"trace={result.trace_path}")
    if result.status != "completed":
        for w in result.warnings:
            typer.echo(f"warning: {w}")


if __name__ == "__main__":
    app()
