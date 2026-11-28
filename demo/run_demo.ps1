# Weekly Reading Brief Agent - full demo (Windows PowerShell). No API keys needed.
# Usage (from repo root):  powershell -ExecutionPolicy Bypass -File demo/run_demo.ps1
$ErrorActionPreference = "Stop"
$ts = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$ws = "workspace/demo-$ts"
$wsKill = "workspace/demo-$ts-killswitch"
$out = "traces/demo-$ts"

function Invoke-DemoCmd([string]$CmdDisplay, [scriptblock]$Action) {
    Write-Host "`$ $CmdDisplay" -ForegroundColor Yellow
    & $Action
}

Write-Host "`n=== 1. Full mock run (fresh library) ===" -ForegroundColor Cyan
Invoke-DemoCmd "uv run agent run --mock --workspace $ws" {
    uv run agent run --mock --workspace $ws
    if ($LASTEXITCODE -ne 0) { throw "mock run failed" }
}

Write-Host "`n=== 2. Second run: every paper is deduplicated against SQLite ===" -ForegroundColor Cyan
Invoke-DemoCmd "uv run agent run --mock --workspace $ws --no-monitor" {
    uv run agent run --mock --workspace $ws --no-monitor
    if ($LASTEXITCODE -ne 0) { throw "dedupe run failed" }
}

Write-Host "`n=== 3. Kill switch: STOP file created mid-run ===" -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $wsKill | Out-Null
$stopPath = Join-Path (Resolve-Path $wsKill) "STOP"
Write-Host "`$ (background after 5.5s) New-Item -ItemType File -Force -Path $wsKill/STOP" -ForegroundColor Yellow
$stopJob = Start-Job -ScriptBlock {
    param($path)
    Start-Sleep -Milliseconds 5500
    New-Item -ItemType File -Force -Path $path | Out-Null
} -ArgumentList $stopPath
Invoke-DemoCmd "uv run agent run --mock --workspace $wsKill --step-delay 1" {
    uv run agent run --mock --workspace $wsKill --step-delay 1
}
Wait-Job $stopJob | Out-Null; Remove-Job $stopJob

Write-Host "`n=== 4. Save demo artifacts into $out ===" -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path "$out/briefs" | Out-Null
New-Item -ItemType Directory -Force -Path "$out/notes" | Out-Null
$runTraces = Get-ChildItem "$ws/traces/*.jsonl" | Sort-Object Name
Invoke-DemoCmd "Copy-Item $ws/traces/*.jsonl, $wsKill/traces/*.jsonl, $ws/briefs/*.md, $ws/notes/*.md -> $out/" {
    Copy-Item $runTraces[0].FullName "$out/01-full-run.jsonl"
    Copy-Item $runTraces[-1].FullName "$out/02-dedupe-rerun.jsonl"
    Copy-Item (Get-ChildItem "$wsKill/traces/*.jsonl" | Select-Object -First 1).FullName "$out/03-kill-switch.jsonl"
    Copy-Item "$ws/briefs/*.md" "$out/briefs/"
    Copy-Item "$ws/notes/*.md" "$out/notes/"
}

Write-Host "`nDone. Briefs (first run, then the same-day rerun -2): $out/briefs/" -ForegroundColor Green
Write-Host "Kill-switch trace (last line says 'stopped by kill switch'):" -ForegroundColor Green
Write-Host "`$ Get-Content $out/03-kill-switch.jsonl | Select-Object -Last 1" -ForegroundColor Yellow
Get-Content "$out/03-kill-switch.jsonl" | Select-Object -Last 1
