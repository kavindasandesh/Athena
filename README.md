<h1 align="center">ATHENA</h1>

## Autonomous Research & Study Assistant

An unattended research agent. On each run it fetches new papers from arXiv, skips the ones already in your library, files notes, extracts deadlines from your inbox files, and writes a reading brief. Where sources disagree on a deadline, it lists every candidate and flags the conflict instead of picking one.

Submission track: Research & Study. Licence: MIT.

Documentation: [AGENT.md](AGENT.md) (architecture and design) · [SAFETY.md](SAFETY.md) (guardrails and kill switch) · [.agentware.toml](.agentware.toml) · [Trap Pack results](tests/trap-pack/RESULTS.md)

## What each run does

1. Fetches arXiv entries matching `TOPIC_KEYWORDS` (and optional RSS feeds).
2. Skips any paper already in the SQLite library at `workspace/library.db`.
3. Writes a note for each new paper to `workspace/notes/`.
4. Extracts deadlines from the files in `inbox/`.
5. Flags conflicts between sources and lists every candidate date.
6. Writes the brief to `workspace/briefs/YYYY-MM-DD.md`.
7. Writes an append-only JSON Lines trace to `workspace/traces/`, and shows a live terminal monitor.

## Quickstart (mock mode, no API key)

Prerequisites: [uv](https://docs.astral.sh/uv/getting-started/installation/) and git. uv installs Python 3.12 for you if needed.

```bash
git clone https://github.com/kavindasandesh/Athena.git
cd Athena
uv sync --extra dev
cp .env.example .env
uv run agent run --mock
```

Outputs go to `workspace/` (git-ignored):
- `workspace/briefs/2026-11-30.md`: the reading brief. It ends with "What I could not do", which lists skipped inputs, conflicts and other limits.
- `workspace/traces/run-<timestamp>.jsonl`: the audit trail for the run.
- `workspace/notes/`: one note per paper.
- `workspace/library.db`: the deduplication database.

Run it a second time and every paper is skipped. A second brief on the same day is saved as `2026-11-30-2.md`. The first brief is never overwritten.

Tests and lint:

```bash
uv run pytest
uv run ruff check .
```

## Try it (2 minutes, no network, no key)

Replay a recorded run from the trace in the repo:

```bash
uv run agent run --replay traces/sample-replay.jsonl --workspace workspace/replayed
```

Then open `workspace/replayed/briefs/` and check the paper quotes, the deadlines with their sources, and the Problem Set 3 conflict.

## Common options

| Command | What it does |
| --- | --- |
| `uv run agent run --mock` | Runs on the sample fixtures and inbox files. No network, no key. |
| `uv run agent run --live` | Fetches real papers from arXiv. No key needed. |
| `--workspace PATH` | Writes outputs to a different folder. Use a new folder for each run to get fresh results. |
| `--step-delay SECONDS` | Pauses before each step, for the kill-switch demo. |
| `--replay PATH` | Rebuilds a brief from a recorded trace, offline. |

Run `uv run agent run --help` for the full list.

## Live mode (optional)

Live mode fetches real papers from arXiv. No API key is needed for this.

```bash
uv run agent run --live --workspace workspace/live
```

Deadlines still come from the sample files in `inbox/`, even in live mode.

Live summaries use Gemini and are optional. They need a free key from https://aistudio.google.com/apikey. Set `LLM_PROVIDER=gemini` and `GEMINI_API_KEY=<your-key>` in `.env`. The model may be unavailable to new users, in which case the run fails with a 404. If that happens, set `LLM_PROVIDER=mock` and the run completes with mock summaries.

Mock mode is the supported default and the one judges should use.

## Kill switch

Create `workspace/STOP`, or press Ctrl+C, during a run. The agent checks for the file before every step. It cancels the pending step, writes "stopped by kill switch" to the trace, and exits cleanly. Delete `workspace/STOP` before the next run.

To try it:

```bash
uv run agent run --mock --step-delay 2
# in a second PowerShell window:
New-Item -ItemType File -Path workspace\STOP -Force
```

## Scheduled runs

`.github/workflows/scheduled-run.yml` runs the mock pipeline daily at 06:00 UTC, and can also be started by hand from the Actions tab. It retries failed steps up to three times. Traces and briefs are uploaded as workflow artifacts and are not committed to the repo. Scheduled runs use mock mode only.

## Honest limits

- **Narrow scope.** The LLM only summarises abstracts. Deduplication, deadline extraction and conflict detection are plain code, not model output.
- **Deadline patterns.** Recognised formats are ISO dates, "Month D, YYYY", "D Month YYYY" and spoken dates like "the fourth of December". Each must appear on a line with a deadline cue such as "due", "deadline" or "submit". Relative dates like "next Friday" are not resolved.
- **Inbox formats.** `.txt` and `.md` files are parsed. `.eml`, `.csv` and `.json` files are not, so they are logged as skipped and listed in the brief.
- **Download cap.** Each run downloads at most 20 papers by default. When the cap is reached the run stops and says so in the brief.
- **Live summaries** depend on an external model that may be unavailable.
- **Scheduled runs** do not test live sources.
- **Trap Pack.** The agent was tested against the Agentware Trap Pack. Some cases were missed or only partly caught. See [tests/trap-pack/RESULTS.md](tests/trap-pack/RESULTS.md) for each case.

## Demo

Recorded run logs (a normal run, a dedupe rerun and a kill-switch run) are in [`traces/`](traces/). `demo/run_demo.ps1` (Windows) and `demo/run_demo.sh` (macOS, Linux, Git Bash) repeat the full demo.

## Licence

MIT. See [LICENSE](LICENSE).
