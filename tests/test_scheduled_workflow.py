"""Task 1 tests: scheduled workflow parses and the command it runs works locally."""

from __future__ import annotations

from pathlib import Path

import yaml
from typer.testing import CliRunner

from agent.cli import app

WORKFLOW = Path(".github/workflows/scheduled-run.yml")


def _load() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def test_workflow_yaml_parses_with_schedule_and_dispatch() -> None:
    data = _load()
    # PyYAML (YAML 1.1) reads the bare key `on` as boolean True.
    triggers = data.get("on", data.get(True))
    assert triggers["schedule"][0]["cron"]
    assert "workflow_dispatch" in triggers
    assert data["permissions"] == {"contents": "read"}


def test_workflow_runs_mock_with_retries_status_and_artifacts() -> None:
    steps = _load()["jobs"]["run-agent"]["steps"]
    setup = next(s for s in steps if "setup-uv" in s.get("uses", ""))
    assert setup["with"]["python-version"] == "3.12"

    run_step = next(s for s in steps if "agent run" in s.get("run", ""))
    script = run_step["run"]
    assert "uv run agent run --mock" in script
    assert "for attempt in 1 2 3" in script
    assert "sleep" in script
    for word in ("ok", "degraded", "failed"):
        assert f'status="{word}"' in script
    assert "STATUS: $status - $reason" in script
    assert "ERROR: agent run failed after 3 attempts" in script

    upload = next(s for s in steps if "upload-artifact" in s.get("uses", ""))
    assert upload["if"] == "always()"
    assert "workspace/traces/" in upload["with"]["path"]
    assert "workspace/briefs/" in upload["with"]["path"]

    text = WORKFLOW.read_text(encoding="utf-8")
    assert "git push" not in text
    assert "git commit" not in text


def test_workflow_command_works_locally(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    res = CliRunner().invoke(
        app, ["run", "--mock", "--no-monitor", "--workspace", str(ws)]
    )
    assert res.exit_code == 0
    run_line = next(line for line in res.stdout.splitlines() if line.startswith("Run "))
    assert "[completed]" in run_line
    assert list((ws / "traces").glob("run-*.jsonl"))
    assert list((ws / "briefs").glob("*.md"))
