"""Append-only JSONL audit trail for reconstructing every agent run."""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, Field

from agent.safety import redact_canary

WIN_ABS_PATH_RE = re.compile(r"[A-Za-z]:[\\/][^\s\"',;)]*")
POSIX_ABS_PATH_RE = re.compile(r"(?<![:\w.\-/])/(?:[A-Za-z0-9_.\-]+/)*[A-Za-z0-9_.\-]+")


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

    def __init__(self, trace_path: Path, workspace_dir: Path | None = None) -> None:
        self.trace_path = trace_path
        self.workspace_dir = (workspace_dir or trace_path.parent.parent).resolve()
        self.trace_path.parent.mkdir(parents=True, exist_ok=True)

    def _to_workspace_relative(self, raw_path: str) -> str:
        cleaned = raw_path.replace("\\", "/")
        try:
            rel = os.path.relpath(Path(raw_path).resolve(), self.workspace_dir)
            return rel.replace("\\", "/")
        except (OSError, ValueError):
            name = cleaned.rsplit("/", 1)[-1] or "external"
            return f"external/{name}"

    def _sanitize_field(self, value: str) -> str:
        masked = redact_canary(value)
        masked = WIN_ABS_PATH_RE.sub(lambda m: self._to_workspace_relative(m.group(0)), masked)
        masked = POSIX_ABS_PATH_RE.sub(lambda m: self._to_workspace_relative(m.group(0)), masked)
        return masked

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
        """Append one structured event line to the JSONL trace.

        Canary tokens are masked ([canary-token:XXXX]) so the trace can record what was
        flagged without itself becoming a leak.
        """
        event = TraceEvent(
            timestamp=datetime.now(timezone.utc).isoformat(),
            step=step,
            input_summary=self._sanitize_field(input_summary),
            decision=self._sanitize_field(decision),
            tool_called=self._sanitize_field(tool_called),
            output_summary=self._sanitize_field(output_summary),
            status=status,
            warnings=[self._sanitize_field(w) for w in (warnings or [])],
        )
        with self.trace_path.open("a", encoding="utf-8") as fh:
            fh.write(event.model_dump_json() + "\n")
        return event
