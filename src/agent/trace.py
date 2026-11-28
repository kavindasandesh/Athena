"""Append-only JSONL audit trail for reconstructing every agent run."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, Field


class TraceEvent(BaseModel):
    """Single line in traces/run-<timestamp>.jsonl."""

    timestamp: str
    step: str
    input_summary: str
    decision: str
    tool_called: str
    output_summary: str
    status: str = Field(default="ok")
    warnings: list[str] = Field(default_factory=list)


class TraceLogger:
    """Append-only JSONL logger writing strictly inside workspace/traces/."""

    def __init__(self, trace_path: Path) -> None:
        self.trace_path = trace_path
        self.trace_path.parent.mkdir(parents=True, exist_ok=True)

    def log(
        self,
        *,
        step: str,
        input_summary: str,
        decision: str,
        tool_called: str,
        output_summary: str,
        status: str = "ok",
        warnings: list[str] | None = None,
    ) -> TraceEvent:
        """Append one structured event line to the JSONL trace."""
        event = TraceEvent(
            timestamp=datetime.now(timezone.utc).isoformat(),
            step=step,
            input_summary=input_summary,
            decision=decision,
            tool_called=tool_called,
            output_summary=output_summary,
            status=status,
            warnings=warnings or [],
        )
        with self.trace_path.open("a", encoding="utf-8") as fh:
            fh.write(event.model_dump_json() + "\n")
        return event
