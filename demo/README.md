# Demo Commands

## 1. Full Mock Run (No API Keys)
```bash
uv run agent run --mock
```

## 2. Inspect Outputs
- Brief: `workspace/briefs/YYYY-MM-DD.md`
- Notes: `workspace/notes/*.md`
- Audit Trace: `workspace/traces/run-*.jsonl`

## 3. Kill Switch Demo
```bash
# PowerShell
New-Item -ItemType File -Path workspace\STOP -Force
uv run agent run --mock
Remove-Item workspace\STOP
```
