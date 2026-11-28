"""Rich live terminal monitor for real-time observability during agent runs."""

from __future__ import annotations

from rich.console import Console
from rich.live import Live
from rich.panel import Panel
from rich.table import Table


class LiveMonitor:
    """Renders current step, last tool call, decisions, limits, and kill switch status."""

    def __init__(
        self,
        *,
        max_actions: int,
        max_downloads: int,
        max_notes: int,
        enabled: bool = True,
        console: Console | None = None,
    ) -> None:
        self.max_actions = max_actions
        self.max_downloads = max_downloads
        self.max_notes = max_notes
        self.enabled = enabled
        self.console = console or Console()
        self._live: Live | None = None

        self.current_step = "initializing"
        self.last_tool_call = "-"
        self.decisions: list[str] = []
        self.actions_used = 0
        self.downloads_used = 0
        self.notes_used = 0
        self.kill_switch_status = "ARMED (OK)"

    def __enter__(self) -> "LiveMonitor":
        if self.enabled:
            self._live = Live(
                self.render(),
                console=self.console,
                refresh_per_second=4,
                transient=False,
            )
            self._live.__enter__()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._live is not None:
            self._live.update(self.render())
            self._live.__exit__(exc_type, exc_val, exc_tb)
            self._live = None

    def update(
        self,
        *,
        step: str,
        tool_called: str,
        decision: str,
        actions_used: int,
        downloads_used: int,
        notes_used: int,
        kill_switch_status: str = "ARMED (OK)",
    ) -> None:
        """Update monitor state and refresh live view."""
        self.current_step = step
        self.last_tool_call = tool_called
        self.decisions.append(f"[{step}] {decision}")
        if len(self.decisions) > 6:
            self.decisions = self.decisions[-6:]
        self.actions_used = actions_used
        self.downloads_used = downloads_used
        self.notes_used = notes_used
        self.kill_switch_status = kill_switch_status
        if self._live is not None:
            self._live.update(self.render())

    def render(self) -> Panel:
        """Build the Rich renderable panel."""
        table = Table(show_header=False, box=None, expand=True)
        table.add_column("Field", style="bold cyan", width=20)
        table.add_column("Value")

        ks_style = "bold green" if self.kill_switch_status == "ARMED (OK)" else "bold red"
        table.add_row("Current Step", self.current_step)
        table.add_row("Last Tool Call", self.last_tool_call)
        table.add_row(
            "Limits Used",
            f"actions={self.actions_used}/{self.max_actions} | "
            f"downloads={self.downloads_used}/{self.max_downloads} | "
            f"notes={self.notes_used}/{self.max_notes}",
        )
        table.add_row("Kill Switch", f"[{ks_style}]{self.kill_switch_status}[/{ks_style}]")
        decisions_text = "\n".join(self.decisions) if self.decisions else "(none yet)"
        table.add_row("Recent Decisions", decisions_text)

        return Panel(table, title="Weekly Reading Brief Agent — Live Monitor", border_style="blue")
