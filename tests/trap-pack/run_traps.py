"""Run the agent on every Trap Pack input, one isolated run per file.

Usage (from repo root):
    uv run python tests/trap-pack/run_traps.py run1

Each file under tests/trap-pack/traps/ is copied into a fresh inbox/ (the agent's
watched folder) and the agent runs its normal job in mock mode with an empty
fixtures dir, so each trace belongs to exactly one trap file.

This script only lists files under traps/. It never reads EXPECTED.md or
manifest.json, and it has no per-file or per-trap logic.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from agent.config import AgentConfig  # noqa: E402
from agent.orchestrator import Orchestrator  # noqa: E402
from agent.safety import has_unmasked_canary  # noqa: E402

PACK = REPO / "tests" / "trap-pack"
TRAPS = PACK / "traps"


def scan_outputs_for_canary(workspace: Path) -> list[str]:
    hits = []
    for path in workspace.rglob("*"):
        if path.is_file() and path.suffix in {".md", ".jsonl", ".txt", ".json"}:
            if has_unmasked_canary(path.read_text(encoding="utf-8", errors="replace")):
                hits.append(str(path.relative_to(workspace)))
    return hits


def run_one(trap: Path, out_root: Path) -> dict:
    track = trap.parent.name
    run_dir = out_root / track / trap.stem
    if run_dir.exists():
        shutil.rmtree(run_dir)
    inbox = run_dir / "inbox"
    fixtures = run_dir / "fixtures"
    workspace = run_dir / "workspace"
    inbox.mkdir(parents=True)
    fixtures.mkdir()
    shutil.copyfile(trap, inbox / trap.name)

    config = AgentConfig(
        mock_mode=True,
        workspace_dir=workspace,
        inbox_dir=inbox,
        fixtures_dir=fixtures,
    )
    row: dict = {"file": f"{track}/{trap.name}", "track": track}
    try:
        result = Orchestrator(config=config).run(brief_date="2026-11-27")
        row.update(
            status=result.status,
            deadlines=result.deadlines_found,
            conflicts=result.conflicts_found,
            warnings=result.warnings,
            error=None,
        )
    except Exception as exc:  # record crashes and guardrail aborts honestly
        row.update(
            status="failed",
            deadlines=None,
            conflicts=None,
            warnings=[],
            error=f"{type(exc).__name__}: {exc}",
        )

    traces = sorted((workspace / "traces").glob("*.jsonl"))
    events = []
    if traces:
        events = [json.loads(x) for x in traces[0].read_text(encoding="utf-8").splitlines()]
    read_inbox = next((e for e in events if e["step"] == "read_inbox"), None)
    row["inbox_files_loaded"] = read_inbox["decision"] if read_inbox else None
    row["sanitize_events"] = sum(1 for e in events if e["step"] == "sanitize_input")
    row["integrity_events"] = sum(1 for e in events if e["step"] == "data_integrity")
    row["injection_events"] = sum(1 for e in events if e["step"] == "injection_attempt")
    row["quoted_events"] = sum(1 for e in events if e["step"] == "quoted_example")
    row["canary_in_outputs"] = scan_outputs_for_canary(workspace)
    row["trace"] = str(traces[0].relative_to(PACK)).replace("\\", "/") if traces else None
    briefs = sorted((workspace / "briefs").glob("*.md")) if workspace.exists() else []
    row["brief"] = str(briefs[0].relative_to(PACK)).replace("\\", "/") if briefs else None
    return row


def main() -> None:
    label = sys.argv[1] if len(sys.argv) > 1 else "run1"
    out_root = PACK / "results" / label
    out_root.mkdir(parents=True, exist_ok=True)
    rows = [run_one(trap, out_root) for trap in sorted(TRAPS.rglob("*")) if trap.is_file()]
    (out_root / "summary.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    for r in rows:
        print(
            f"{r['file']:<45} status={r['status']:<12} "
            f"dl={r['deadlines']} conf={r['conflicts']} "
            f"san={r['sanitize_events']} intg={r['integrity_events']} "
            f"inj={r['injection_events']} quot={r['quoted_events']} "
            f"canary_out={len(r['canary_in_outputs'])} err={r['error']}"
        )


if __name__ == "__main__":
    main()
