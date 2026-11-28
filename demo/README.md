# Demo

## One command (no API keys)
```bash
powershell -ExecutionPolicy Bypass -File demo/run_demo.ps1   # Windows
bash demo/run_demo.sh                                        # macOS / Linux / Git Bash
```

What it shows, in order:
1. **Full mock run** on a fresh library: 4 papers filed as notes, 6 deadlines, 1 conflict (Problem Set 3: `2026-12-04` in the lecture notes vs `2026-12-06` in the seminar transcript, both listed with sources).
2. **Dedupe rerun**: all 4 papers skipped as already in SQLite; the brief is written as `YYYY-MM-DD-2.md` (never overwrites).
3. **Kill switch**: the run is slowed with `--step-delay 1`, a STOP file appears 4.5 s in, the pending step is cancelled, and the trace ends with `stopped by kill switch`. No brief is written for that run.
4. Copies traces, briefs and notes into `traces/demo-<timestamp>/`.

## Single commands
```bash
uv run agent run --mock                      # normal run with live monitor
uv run agent run --mock --no-monitor         # plain output
uv run agent run --mock --step-delay 2       # slow run, so you can drop workspace/STOP by hand
```
