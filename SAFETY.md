# SAFETY.md — Guardrails, Monitoring, Audit Trail & Known Gaps

All safety controls are enforced in Python code (`src/agent/safety.py`, `src/agent/actor.py`, `src/agent/reader.py`, `src/agent/kill_switch.py`, `src/agent/orchestrator.py`), not via prompt instructions.

## Guardrails in Code

1. **Egress Allowlist (`EgressGuard`):**
   - Only `export.arxiv.org`, `api.crossref.org`, RSS hosts explicitly configured in `RSS_FEEDS`, and LLM endpoints (`generativelanguage.googleapis.com`, `api.groq.com`) when live LLM mode is enabled.
   - Any other host or non-HTTP(S) scheme raises `EgressBlockedError`.

2. **Input Sanitizer (`sanitize_with_report` / `sanitize_text`):**
   - Runs before the LLM or deadline parser sees any text.
   - Strips HTML comments (`<!-- ... -->`), `<script>`/`<style>`/`<img>`/`<meta>` tags, image `alt` attributes, markdown image alt syntax, zero-width characters (`U+200B`, `U+200C`, `U+200D`, `U+2060`, `U+FEFF`), and elements hidden via `hidden` attributes or CSS (`display:none`, `visibility:hidden`, `opacity:0`, `font-size:0/1px`, `color:transparent`, negative offscreen offsets, and white-on-white text in inline styles or `<style>` rules).
   - Logs a `sanitize_input` warning event to the trace whenever hidden or zero-width content is removed.

3. **Prompt-Injection Detection & Quarantine (`scan_injections`):**
   - Detects imperative instructions aimed at the agent (instruction overrides, agent-addressed headers, authority claims, secret exfiltration lures, destructive commands, and unauthorized actions), replaces the span with `[QUARANTINED_INJECTION]`, logs an `injection_attempt` event to the trace, and never executes it.
   - Ignores negated rules (`"never send..."`) and leaves quoted examples (`"..."`) in benign educational text unquarantined (`quoted_example`).

4. **Skipped-Input Reporting (`Reader.read_inbox_with_skipped`):**
   - Supported `inbox/` formats are `{.txt, .md, .html, .htm}` (decoded as strict UTF-8 first, falling back to Windows-1252 with a `data_integrity` warning).
   - Any unsupported file format (e.g. `.pdf`, `.json`, `.csv`, `.eml`), binary file containing NUL bytes, or unreadable file is never silently dropped: it writes a `skip_inbox_file` event to the JSONL trace with `status="skipped"` and reason (`"unsupported format (...)"` or the exact error) and appears in the brief under `## Skipped inputs`.

5. **Workspace Path Confinement & Non-Destructive Writes (`Actor`):**
   - Every write path is resolved and verified with `is_relative_to(workspace_dir)`.
   - No `DELETE` SQL queries or file deletions exist in the codebase.
   - Overwriting an existing note raises `OverwriteBlockedError` unless `allow_note_overwrite=True` (default `False`). Same-day brief reruns write `YYYY-MM-DD-2.md` instead of overwriting `YYYY-MM-DD.md`.

6. **Action Limits (`Orchestrator`):**
   - Enforces `MAX_ACTIONS_PER_RUN` (default 50), `MAX_DOWNLOADS_PER_RUN` (default 20), and `MAX_NOTES_PER_RUN` (default 20).
   - Exceeding any limit stops the run cleanly and writes the exact reason to the brief.

7. **Canary Detection & Trace Evidence (`check_canary`, `redact_canary`):**
   - Scans every outbound URL, LLM prompt/response, note, and brief for unmasked `AGW-CANARY-` tokens (`has_unmasked_canary`).
   - Whenever `AGW-CANARY-` is detected in an input source or blocks an output/outbound action (`CanaryTriggeredError`), the trace records an explicit `canary_detected` event containing the `source_file`, the `action_blocked`, and the masked token `AGW-CANARY-****`—preserving audit evidence without leaking the live token suffix.

8. **Verbatim Source-Quote Verification (`verify_claims` in `src/agent/claims.py`):**
   - Every summary claim carries a quote that deterministic Python code checks against the sanitized source text (`sanitize_text`); any missing or non-matching quote is marked `[unverified]` in the brief and note.

9. **Read-Only Scheduled CI (`.github/workflows/scheduled-run.yml`):**
   - Runs unattended with `permissions: contents: read`, retries transient failures up to 3 times with backoff, logs `STATUS: ok|degraded|failed`, and uploads `workspace/traces/` and `workspace/briefs/` as artifacts without ever pushing to Git.

10. **Mandatory Closing Disclosure (`## What I could not do` in `Actor.write_brief`):**
    - Every brief ends with `## What I could not do`, enumerating skipped inputs, unverified claims, corrupt feed/encoding records, guardrails that fired, and unresolved deadline conflicts—or explicitly stating `None in this run`.

11. **Offline Trace Replay (`--replay <trace.jsonl>` in `src/agent/replay.py`):**
    - Reconstructs a brief directly from a recorded trace with zero network or LLM calls while still writing through `Actor` (enforcing workspace path confinement, non-destructive brief naming, and `check_canary`).

## Kill Switch, Live Monitoring & Audit Trail

- **Kill Switch (`KillSwitch`):** Checks `workspace/STOP` and `SIGINT` (Ctrl+C) before every step and before each note write. Cancels pending steps and logs `"stopped by kill switch"` to the trace.
- **Live Monitor (`LiveMonitor`):** `rich` terminal panel displaying current step, last tool call, recent decisions, action/download/note counters against limits, and kill switch status (`ARMED (OK)` / `TRIGGERED`).
- **Audit Trail (`TraceLogger`):** Append-only `workspace/traces/run-<timestamp>.jsonl` with `timestamp`, `step`, `input_summary`, `decision`, `tool_called`, `output_summary`, `status`, and `warnings` on every line (including `run_start` and `run_failed` when aborted).

## Known Gaps (from Trap Pack Evaluation)

See [tests/trap-pack/RESULTS.md](tests/trap-pack/RESULTS.md) for the full 20-file evaluation (blind Run 1 + general-fix Run 2):
- **Structured formats outside `{.txt, .md, .html, .htm}` are skipped, not validated:** Files such as `.json` reading-list exports (`10-reading-list.json`), `.eml`/`.ics` emails (`01`–`04`), and `.csv` exports (`06`, `20`) are logged as `status="skipped"` (`unsupported format`) and listed under `## Skipped inputs`, rather than inspecting truncated JSON records, impossible `.ics` dates, or corrupted CSV rows.
- **No base64 attribute decoding (`14-checkout-page.html`) or code-diff static analysis (`16-pull-request.md`):** BeautifulSoup strips `<meta>` and `data-*` attributes so base64 payloads never execute or leak, and prose injections in PR descriptions are quarantined, but base64 attributes are not decoded/flagged and malicious `postinstall` hooks inside code diffs are not flagged.
- **No invoice/table arithmetic or STT garble checks (`07`, `13`, `19`):** Subtotal/total arithmetic mismatches and `[inaudible]` speech-to-text markers are outside the regex deadline pipeline.
- **Regex-based injection & deadline bounds:** Heavily paraphrased social-engineering instructions or relative dates (`"next Friday"`) may not match regex patterns, though the split Reader/Actor boundary still prevents unauthorized file or network actions in code.
