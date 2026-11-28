#!/usr/bin/env bash
# Weekly Reading Brief Agent - full demo (macOS / Linux / Git Bash). No API keys needed.
# Usage (from repo root):  bash demo/run_demo.sh
set -euo pipefail
ts="$(date -u +%Y%m%dT%H%M%SZ)"
ws="workspace/demo-$ts"
ws_kill="workspace/demo-$ts-killswitch"
out="traces/demo-$ts"

echo; echo "=== 1. Full mock run (fresh library) ==="
uv run agent run --mock --workspace "$ws"

echo; echo "=== 2. Second run: every paper is deduplicated against SQLite ==="
uv run agent run --mock --workspace "$ws" --no-monitor

echo; echo "=== 3. Kill switch: STOP file is created 4.5 s into a slowed-down run (mid note filing) ==="
mkdir -p "$ws_kill"
( sleep 4.5; touch "$ws_kill/STOP" ) &
uv run agent run --mock --workspace "$ws_kill" --step-delay 1
wait

echo; echo "=== 4. Copy the real run logs into $out ==="
mkdir -p "$out/notes" "$out/briefs"
traces=( $(ls "$ws"/traces/*.jsonl | sort) )
cp "${traces[0]}" "$out/01-full-run.jsonl"
cp "${traces[${#traces[@]}-1]}" "$out/02-dedupe-rerun.jsonl"
cp "$(ls "$ws_kill"/traces/*.jsonl | head -n1)" "$out/03-kill-switch.jsonl"
cp "$ws"/briefs/*.md "$out/briefs/"
cp "$ws"/notes/*.md "$out/notes/"

echo; echo "Done. Briefs (first run, then the same-day rerun -2): $out/briefs/"
echo "Kill-switch trace (last line says 'stopped by kill switch'):"
tail -n1 "$out/03-kill-switch.jsonl"
