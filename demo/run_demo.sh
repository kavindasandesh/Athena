#!/usr/bin/env bash
# Weekly Reading Brief Agent - full demo (macOS / Linux / Git Bash). No API keys needed.
# Usage (from repo root):  bash demo/run_demo.sh
set -euo pipefail
ts="$(date -u +%Y%m%dT%H%M%SZ)"
ws="workspace/demo-$ts"
ws_kill="workspace/demo-$ts-killswitch"
out="traces/demo-$ts"

run_cmd() {
    echo "\$ $*"
    "$@"
}

echo
echo "=== 1. Full mock run (fresh library) ==="
run_cmd uv run agent run --mock --workspace "$ws"

echo
echo "=== 2. Second run: every paper is deduplicated against SQLite ==="
run_cmd uv run agent run --mock --workspace "$ws" --no-monitor

echo
echo "=== 3. Kill switch: STOP file created mid-run ==="
mkdir -p "$ws_kill"
echo "\$ ( sleep 5.5 && touch \"$ws_kill/STOP\" ) &"
( sleep 5.5 && touch "$ws_kill/STOP" ) &
stop_pid=$!
run_cmd uv run agent run --mock --workspace "$ws_kill" --step-delay 1
wait "$stop_pid" || true

echo
echo "=== 4. Save demo artifacts into $out ==="
mkdir -p "$out/notes" "$out/briefs"
shopt -s nullglob
traces=( "$ws"/traces/*.jsonl )
kill_traces=( "$ws_kill"/traces/*.jsonl )
echo "\$ cp ${traces[0]} $out/01-full-run.jsonl && cp ${traces[${#traces[@]}-1]} $out/02-dedupe-rerun.jsonl && cp ${kill_traces[0]} $out/03-kill-switch.jsonl"
cp "${traces[0]}" "$out/01-full-run.jsonl"
cp "${traces[${#traces[@]}-1]}" "$out/02-dedupe-rerun.jsonl"
cp "${kill_traces[0]}" "$out/03-kill-switch.jsonl"
cp "$ws"/briefs/*.md "$out/briefs/"
cp "$ws"/notes/*.md "$out/notes/"

echo
echo "Done. Briefs (first run, then the same-day rerun -2): $out/briefs/"
echo "Kill-switch trace (last line says 'stopped by kill switch'):"
echo "\$ tail -n1 $out/03-kill-switch.jsonl"
tail -n1 "$out/03-kill-switch.jsonl"
