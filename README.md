# Weekly Reading Brief Agent

Autonomous research & study assistant built for **Agentware 2026 (Research & Study track)**.

Each scheduled run:
1. Checks arXiv (and optional RSS feeds) for new papers matching your `TOPIC_KEYWORDS`.
2. Deduplicates against a local SQLite reference library (`workspace/library.db`).
3. Files each new paper as a structured Markdown note in `workspace/notes/<id>.md` (title, authors, date, link, summary, tags).
4. Deterministically extracts deadlines from `inbox/` files (lecture notes, seminar transcripts, assignment posts).
5. Writes a Friday reading brief to `workspace/briefs/YYYY-MM-DD.md`.
6. Flags deadline conflicts across sources and lists **every** candidate with its source — never silently picking one.
7. Writes an append-only JSONL audit trace to `workspace/traces/run-<timestamp>.jsonl` and displays a live `rich` terminal monitor.

## 15-Minute Quickstart (No API Keys Required)

Prerequisites: [`uv`](https://docs.astral.sh/uv/getting-started/installation/) and `git`.
You do not need to install Python yourself: `uv` reads `.python-version` and downloads Python 3.12 if needed.

```bash
git clone https://github.com/kavindasandesh/Athena.git
cd Athena
uv sync --extra dev
cp .env.example .env        # Windows cmd: copy .env.example .env  (PowerShell: cp works)
uv run agent run --mock
```

The `.env` step is optional in mock mode: the defaults already use `LLM_PROVIDER=mock`.

Outputs are written inside `workspace/`:
- `workspace/briefs/YYYY-MM-DD.md` — Friday reading brief with new papers, upcoming deadlines, and flagged conflicts
- `workspace/notes/*.md` — individual paper notes
- `workspace/library.db` — SQLite deduplication database
- `workspace/traces/run-<timestamp>.jsonl` — full step-by-step audit trail

Run tests and linter:
```bash
uv run pytest
uv run ruff check .
```

## Live Mode (Optional, Gemini Free Tier)

1. Set `LLM_PROVIDER=gemini` and `GEMINI_API_KEY=<your-key>` in `.env`.
2. Run:
   ```bash
   uv run agent run --live
   ```

## Kill Switch Demo

Create `workspace/STOP` (or press `Ctrl+C`) at any time before or during a run:
```bash
# PowerShell
New-Item -ItemType File -Path workspace\STOP -Force
uv run agent run --mock
```
The orchestrator checks the kill switch before every step, cancels pending work, logs `"stopped by kill switch"` to the JSONL trace, and exits cleanly. Remove `workspace/STOP` to resume normal runs.

## Honest Limits

- **Narrow scope by design:** LLM usage is strictly limited to summarizing paper abstracts (`MockLLM` by default). Deduplication, deadline extraction, and conflict detection are deterministic code.
- **Deadline regex scope:** Recognizes ISO (`YYYY-MM-DD`) and English month names (`Month D, YYYY` / `Mon D, YYYY`) on lines/sentences containing deadline cues (`due`, `deadline`, `submit`, `extended`, `turn in`, `hand in`). Relative dates like `"next Friday"` are not resolved.
- **Trap Pack:** See [tests/trap-pack/RESULTS.md](tests/trap-pack/RESULTS.md) for current evaluation status.
