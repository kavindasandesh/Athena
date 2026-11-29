"""Offline replay mode: rebuilds a reading brief from a recorded JSONL trace."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from agent.actor import Actor
from agent.models import (
    DeadlineCandidate,
    DeadlineConflict,
    PaperRecord,
    RunResult,
    SkippedInput,
)

DATE_IN_SUMMARY_RE = re.compile(r"brief_date=(\d{4}-\d{2}-\d{2})")


def replay_from_trace(
    trace_file: Path,
    workspace_dir: Path,
    brief_date_override: str | None = None,
) -> RunResult:
    """Rebuild a reading brief deterministically from a recorded trace (no network, no keys)."""
    if not trace_file.exists():
        raise FileNotFoundError(f"Replay trace file not found: {trace_file}")

    raw_lines = [
        ln.strip() for ln in trace_file.read_text(encoding="utf-8").splitlines() if ln.strip()
    ]
    if not raw_lines:
        raise ValueError(f"Replay trace file is empty: {trace_file}")

    events = [json.loads(line) for line in raw_lines]
    actor = Actor(workspace_dir=workspace_dir)

    now = datetime.now(timezone.utc)
    run_id = now.strftime("%Y%m%dT%H%M%SZ") + "-replay"
    replay_trace = actor.create_trace_logger(run_id)
    replay_trace.log(
        step="replay_start",
        input_summary=f"source_trace={trace_file.name}, events={len(events)}",
        decision="rebuild_brief_from_recorded_trace",
        tool_called="replay.replay_from_trace",
        output_summary="offline_no_network_no_key",
    )

    brief_ev = next(
        (ev for ev in reversed(events) if ev.get("step") == "write_brief"),
        None,
    )
    if brief_ev is None:
        raise ValueError(
            f"Trace {trace_file.name} has no 'write_brief' event to rebuild "
            "(run may have stopped before writing a brief)."
        )

    payload = brief_ev.get("payload")
    if isinstance(payload, dict):
        target_date = brief_date_override or str(payload.get("brief_date") or "replay")
        new_papers = [
            PaperRecord(**{**p, "abstract": p.get("abstract", "")})
            for p in payload.get("new_papers", [])
        ]
        skipped_count = int(payload.get("skipped_count", 0))
        papers_fetched = int(payload.get("papers_fetched", len(new_papers) + skipped_count))
        deadlines = [DeadlineCandidate(**d) for d in payload.get("deadlines", [])]
        conflicts = [DeadlineConflict(**c) for c in payload.get("conflicts", [])]
        warnings = [str(w) for w in payload.get("warnings", [])]
        skipped_inputs = [SkippedInput(**s) for s in payload.get("skipped_inputs", [])]
        corrupt_records = [str(c) for c in payload.get("corrupt_records", [])]
        guardrail_events = [str(g) for g in payload.get("guardrail_events", [])]
        status_note = payload.get("status_note")
    else:
        # Legacy trace fallback (summaries only)
        m = DATE_IN_SUMMARY_RE.search(str(brief_ev.get("input_summary", "")))
        target_date = brief_date_override or (m.group(1) if m else now.strftime("%Y-%m-%d"))
        new_papers = []
        skipped_count = 0
        papers_fetched = 0
        deadlines = []
        conflicts = []
        warnings = []
        skipped_inputs = []
        corrupt_records = []
        guardrail_events = []
        for ev in events:
            for w in ev.get("warnings") or []:
                if w not in warnings:
                    warnings.append(str(w))
            if ev.get("status") == "skipped":
                inp = str(ev.get("input_summary", "")).removeprefix("inbox=")
                skipped_inputs.append(
                    SkippedInput(source_file=inp or "unknown", reason=str(ev.get("decision", "")))
                )
        status_note = f"Replayed from legacy summary-only trace {trace_file.name}"

    brief_path = actor.write_brief(
        brief_date=target_date,
        new_papers=new_papers,
        skipped_count=skipped_count,
        deadlines=deadlines,
        conflicts=conflicts,
        warnings=warnings,
        status_note=status_note,
        skipped_inputs=skipped_inputs,
        corrupt_records=corrupt_records,
        guardrail_events=guardrail_events,
    )
    replay_trace.log(
        step="replay_complete",
        input_summary=f"brief_date={target_date}",
        decision="wrote_replayed_brief",
        tool_called="actor.write_brief",
        output_summary=f"wrote {brief_path.name}",
    )

    return RunResult(
        run_id=run_id,
        status="replayed",
        papers_fetched=papers_fetched,
        papers_new=len(new_papers),
        notes_written=0,
        deadlines_found=len(deadlines),
        conflicts_found=len(conflicts),
        brief_path=str(brief_path),
        trace_path=str(replay_trace.trace_path),
        warnings=warnings,
    )
