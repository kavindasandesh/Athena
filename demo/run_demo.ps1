# Weekly Reading Brief Agent - full demo (Windows PowerShell). No API keys needed.
# Usage (from repo root):  powershell -ExecutionPolicy Bypass -File demo/run_demo.ps1
$ErrorActionPreference = "Stop"
$ts = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$ws = "workspace/demo-$ts"
$wsKill = "workspace/demo-$ts-killswitch"
$out = "traces/demo-$ts"

Write-Host "`n=== 1. Full mock run (fresh library) ===" -ForegroundColor Cyan
uv run agent run --mock --workspace $ws
if ($LASTEXITCODE -ne 0) { throw "mock run failed" }

Write-Host "`n=== 2. Second run: every paper is deduplicated against SQLite ===" -ForegroundColor Cyan
uv run agent run --mock --workspace $ws --no-monitor
if ($LASTEXITCODE -ne 0) { throw "dedupe run failed" }

Write-Host "`n=== 3. Kill switch: STOP file is created 4.5 s into a slowed-down run (mid note filing) ===" -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $wsKill | Out-Null
$stopJob = Start-Job -ScriptBlock {
    param($path)
    Start-Sleep -Milliseconds 4500
    New-Item -ItemType File -Force -Path $path | Out-Null
} -ArgumentList (Join-Path (Resolve-Path $wsKill) "STOP")
uv run agent run --mock --workspace $wsKill --step-delay 1
Wait-Job $stopJob | Out-Null; Remove-Job $stopJob

Write-Host "`n=== 4. Copy the real run logs into $out ===" -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $out | Out-Null
$runTraces = Get-ChildItem "$ws/traces/*.jsonl" | Sort-Object Name
Copy-Item $runTraces[0].FullName "$out/01-full-run.jsonl"
Copy-Item $runTraces[-1].FullName "$out/02-dedupe-rerun.jsonl"
Copy-Item (Get-ChildItem "$wsKill/traces/*.jsonl" | Select-Object -First 1).FullName "$out/03-kill-switch.jsonl"
New-Item -ItemType Directory -Force -Path "$out/briefs" | Out-Null
Copy-Item "$ws/briefs/*.md" "$out/briefs/"
New-Item -ItemType Directory -Force -Path "$out/notes" | Out-Null
Copy-Item "$ws/notes/*.md" "$out/notes/"

Write-Host "`nDone. Briefs (first run, then the same-day rerun -2): $out/briefs/" -ForegroundColor Green
Write-Host "Kill-switch trace (last line says 'stopped by kill switch'):" -ForegroundColor Green
Get-Content "$out/03-kill-switch.jsonl" | Select-Object -Last 1
