# AGENT.md — Architecture & Design Choices

- **Track:** Research & Study (`Agentware 2026`)
- **Models:**
  - Default: `MockLLM` (deterministic 2-sentence extractive summarizer, offline, zero keys)
  - Optional: `GeminiLLM` (`gemini-2.5-flash` via `google-genai`, free tier, enabled via `LLM_PROVIDER=gemini`)

## Architecture: Split Reader and Actor

1. **Reader (`src/agent/reader.py`)**
   - Reads untrusted external feeds (arXiv Atom XML, RSS feeds) and local `inbox/` files (`.txt`, `.md`, `.html`, `.htm`).
   - Returns **only** structured Pydantic v2 records (`PaperRecord`, `InboxItem`, `SkippedInput`). Unsupported or unreadable `inbox/` files are returned as `SkippedInput` records so they are logged in the trace (`status="skipped"`) and listed in the brief rather than silently dropped.
   - Has no file-write capability, no SQLite access, and no tool execution.
   - All outbound HTTP calls pass through `EgressGuard` (`src/agent/safety.py`).

2. **Actor (`src/agent/actor.py`)**
   - The **only** component permitted to write files or mutate `workspace/library.db`.
   - Enforces `Path.resolve().is_relative_to(workspace_dir)` on every path before writing.
   - Refuses to overwrite existing notes unless `allow_note_overwrite=True` (off by default).
   - Runs `check_canary` on every note and brief before writing to disk.

3. **Orchestrator (`src/agent/orchestrator.py`)**
   - Executes steps in a fixed order: `fetch_arxiv` → `fetch_rss` → `dedupe` → `file_note` → `read_inbox` → `extract_deadlines` → `write_brief`.
   - Checks `KillSwitch` (`workspace/STOP` or `SIGINT`) before every step and before each note write.
   - Enforces `max_actions_per_run` (50), `max_downloads_per_run` (20), and `max_notes_per_run` (20).
   - Records every step to `TraceLogger` (`workspace/traces/run-<timestamp>.jsonl`) and updates `LiveMonitor` (`src/agent/monitor.py`).

## Key Design Choices (Q&A for Judges)

- **Why split Reader and Actor?** Untrusted web/inbox text never shares a trust boundary with file-system or database writes. Even if hostile text enters a `PaperRecord`, the Reader cannot write files or invoke tools.
- **Why SQLite (`sqlite3`) without an ORM?** Zero external DB server, single-file portability inside `workspace/library.db`, and explicit SQL with no `DELETE` statements so library rows are never accidentally removed.
- **Why deterministic regex for deadlines and conflicts instead of an LLM?** Students cannot afford silent hallucinations on assignment due dates. Regex + keyword cues (`src/agent/deadlines.py`) are 100% reproducible, fast, and auditable, and conflict detection groups by normalized deliverable name to surface every conflicting source side-by-side.
- **Why `MockLLM` as default?** Guarantees a stranger can clone and run `uv run agent run --mock` in under 15 minutes with zero API keys, zero network flakiness, and deterministic test results.
- **Why does a same-day rerun write `YYYY-MM-DD-2.md` instead of replacing the brief?** The agent may never destroy data. An early demo showed a rerun overwriting the first brief and losing its list of filed papers, so the Actor now picks the next free filename.
- **Why `--step-delay`?** A mock run finishes in well under a second, too fast to drop a STOP file by hand. The flag (default 0) only pauses before each kill-switch check, so the kill switch can be shown stopping a run mid-way. It changes no logic.
- **Why `run_start` and `run_failed` trace lines?** Every run must be reconstructable, including runs a guardrail aborts (for example a canary hit). The orchestrator logs the failure, then re-raises it, and the CLI exits with code 1.
