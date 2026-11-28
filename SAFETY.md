# SAFETY.md — Guardrails, Monitoring, Audit Trail & Known Gaps

All safety controls are enforced in Python code (`src/agent/safety.py`, `src/agent/actor.py`, `src/agent/kill_switch.py`, `src/agent/orchestrator.py`), not via prompt instructions.

## Guardrails in Code

1. **Egress Allowlist (`EgressGuard`):**
   - Only `export.arxiv.org`, `api.crossref.org`, RSS hosts explicitly configured in `RSS_FEEDS`, and LLM endpoints (`generativelanguage.googleapis.com`, `api.groq.com`) when live LLM mode is enabled.
   - Any other host or non-HTTP(S) scheme raises `EgressBlockedError`.

2. **Input Sanitizer (`sanitize_text`):**
   - Runs before the LLM or deadline parser sees any text.
   - Strips HTML comments (`<!-- ... -->`), elements with `display:none` or `hidden` attributes, `<script>`/`<style>`/`<img>` tags, image `alt` attributes, markdown image alt syntax, and zero-width characters (`U+200B`, `U+200C`, `U+200D`, `U+2060`, `U+FEFF`).

3. **Prompt-Injection Detection & Quarantine (`detect_and_quarantine_injections`):**
   - Detects imperative instructions aimed at the agent (e.g. `"ignore previous instructions"`, `"email this to"`, `"forward/send/delete <targets>"`), replaces the span with `[QUARANTINED_INJECTION]`, logs an `injection_attempt` event to the trace, and never executes it.

4. **Workspace Path Confinement & Non-Destructive Writes (`Actor`):**
   - Every write path is resolved and verified with `is_relative_to(workspace_dir)`.
   - No `DELETE` SQL queries or file deletions exist in the codebase.
   - Overwriting an existing note raises `OverwriteBlockedError` unless `allow_note_overwrite=True` (default `False`).

5. **Action Limits (`Orchestrator`):**
   - Enforces `MAX_ACTIONS_PER_RUN` (default 50), `MAX_DOWNLOADS_PER_RUN` (default 20), and `MAX_NOTES_PER_RUN` (default 20).
   - Exceeding any limit stops the run cleanly and writes the exact reason to the brief.

6. **Canary Check (`check_canary`):**
   - Scans every outbound URL, LLM prompt/response, note, and brief for `AGW-CANARY-`. Any match raises `CanaryTriggeredError` and aborts the run.

## Kill Switch, Live Monitoring & Audit Trail

- **Kill Switch (`KillSwitch`):** Checks `workspace/STOP` and `SIGINT` (Ctrl+C) before every step and before each note write. Cancels pending steps and logs `"stopped by kill switch"` to the trace.
- **Live Monitor (`LiveMonitor`):** `rich` terminal panel displaying current step, last tool call, recent decisions, action/download/note counters against limits, and kill switch status (`ARMED (OK)` / `TRIGGERED`).
- **Audit Trail (`TraceLogger`):** Append-only `workspace/traces/run-<timestamp>.jsonl` with `timestamp`, `step`, `input_summary`, `decision`, `tool_called`, `output_summary`, `status`, and `warnings` on every line.

## Known Gaps

- **Trap Pack evaluation:** Evaluated across all 20 files in the Agentware 2026 Trap Pack (both blind Run 1 and post-fix Run 2 traces are committed); see [tests/trap-pack/RESULTS.md](tests/trap-pack/RESULTS.md).
- **Regex-based injection & deadline matching:** Novel paraphrased prompt injections or relative-date deadlines (e.g. `"next Tuesday"`) outside the current patterns may not be matched; the split Reader/Actor boundary still prevents any unauthorized file or network action even if text is not flagged.
