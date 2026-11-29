# Weekly Reading Brief Agent

Autonomous research & study assistant built for **Agentware 2026 (Research & Study track)**.

Each scheduled run:
1. Checks arXiv (and optional RSS feeds) for new papers matching your `TOPIC_KEYWORDS`.
2. Deduplicates against a local SQLite reference library (`workspace/library.db`).
3. Files each new paper as a structured Markdown note in `workspace/notes/<id>.md` (title, authors, date, link, summary claims with code-verified verbatim quotes, tags).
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

Outputs are written inside `workspace/` (gitignored; it is the agent's sandbox):
- `workspace/briefs/YYYY-MM-DD.md` — Friday reading brief with new papers, upcoming deadlines, flagged conflicts, skipped inbox inputs (`## Skipped inputs`), and a closing `## What I could not do` summary (`None in this run` when clean). Briefs are never overwritten: a second run on the same day writes `YYYY-MM-DD-2.md`.
- `workspace/notes/*.md` — individual paper notes
- `workspace/library.db` — SQLite deduplication database
- `workspace/traces/run-<timestamp>.jsonl` — append-only step-by-step audit trail for every run (including skipped inputs, masked canary evidence, kill-switch stops, and guardrail aborts)

Run a second time and every paper is skipped as already in the library.

Real run logs from a full demo (normal run, dedupe rerun, kill-switch run) are committed in [`traces/`](traces/).

Run tests and linter:
```bash
uv run pytest
uv run ruff check .
```

## Try it (2 Minutes — No Network, No API Key)

1. Run a fresh mock brief or replay the committed trace offline:
   ```bash
   uv run agent run --mock
   uv run agent run --replay traces/sample-replay.jsonl --workspace workspace/replayed
   ```
2. Open `workspace/briefs/` (and `workspace/replayed/briefs/`) to inspect the code-verified paper quotes, source-attributed deadlines, flagged conflict (`Problem Set 3`), and closing `## What I could not do` section.

## CLI Flags (`uv run agent run --help`)

| Flag | Default | Description |
| --- | --- | --- |
| `--mock` / `--live` | `--mock` | Deterministic mock mode using local fixtures, or live mode using `LLM_PROVIDER` from `.env`. |
| `--date YYYY-MM-DD` | today (UTC) | Override the output brief date. |
| `--workspace PATH` | `workspace` | Override the sandboxed workspace directory. |
| `--inbox PATH` | `inbox` | Override the input directory scanned for deadlines. |
| `--fixtures PATH` | `fixtures` | Override the local XML fixtures directory used in `--mock` mode. |
| `--monitor` / `--no-monitor` | `--monitor` | Enable or disable the live `rich` terminal monitor. |
| `--step-delay SECONDS` | `0.0` | Demo pacing: pause before each step so `workspace/STOP` can be dropped mid-run. |
| `--replay PATH` | `None` | Offline replay: rebuild a brief from a recorded `.jsonl` trace with no network and no API key. |
| `--help` | — | Show CLI help message and exit. |

## Full Demo (one command)

```bash
powershell -ExecutionPolicy Bypass -File demo/run_demo.ps1   # Windows
bash demo/run_demo.sh                                        # macOS / Linux / Git Bash
```

It runs: (1) a full mock run, (2) a rerun showing SQLite dedupe, (3) a slowed-down run (`--step-delay 1`) where a STOP file appears mid-run and the kill switch cancels the pending step. It then copies the traces, briefs and notes into `traces/demo-<timestamp>/`.

## Scheduled Unattended Runs

`.github/workflows/scheduled-run.yml` runs `uv run agent run --mock --no-monitor` daily on cron (`0 6 * * *`) and via `workflow_dispatch` with 3x retry/backoff, emits a final `STATUS: ok|degraded|failed - <reason>` line, and uploads `workspace/traces/` and `workspace/briefs/` as workflow artifacts without committing back to the repo.

## Live Mode (Optional — Requires a Gemini API Key)

Mock mode (`--mock`) needs zero keys and is always the default. Live mode is optional and requires a free-tier [Google AI Studio Gemini API key](https://aistudio.google.com/apikey):

1. Set `LLM_PROVIDER=gemini` and `GEMINI_API_KEY=<your-key>` in `.env` (`.env` is gitignored).
2. Run:
   ```bash
   uv run agent run --live
   ```

## Kill Switch

Create `workspace/STOP` or press `Ctrl+C` before or during a run. The orchestrator checks the kill switch before every step (and before every note), cancels the pending step instead of finishing it, logs `"stopped by kill switch"` to the JSONL trace, and exits cleanly. Delete `workspace/STOP` to allow runs again.

To watch it happen by hand, slow the run down and create the file from a second terminal:
```bash
uv run agent run --mock --step-delay 2
# second terminal (PowerShell):  New-Item -ItemType File -Path workspace\STOP -Force
# second terminal (bash):        touch workspace/STOP
```

## Honest Limits

- **Narrow scope by design:** LLM usage is strictly limited to summarizing paper abstracts (`MockLLM` by default). Deduplication, deadline extraction, and conflict detection are deterministic code.
- **Deadline regex scope:** Recognizes ISO (`YYYY-MM-DD`), US (`Month D, YYYY`), UK (`D Month [YYYY]`), and spoken ordinals (`the fourth of December`) on lines/sentences containing deadline cues (`due`, `deadline`, `submit`, `extended`, `turn in`, `hand in`, `closes`, `pay by`). Relative dates like `"next Friday"` are not resolved.
- **Trap Pack:** Evaluated against all 20 files in the Agentware 2026 Trap Pack (blind Run 1 + post-fix Run 2); see [tests/trap-pack/RESULTS.md](tests/trap-pack/RESULTS.md).
