"""Task 3 tests: verify CLI --help lists every agent flag documented in README.md."""

from __future__ import annotations

import re
from pathlib import Path

from typer.testing import CliRunner

from agent.cli import app

ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*m")
FLAG_RE = re.compile(r"(?<![A-Za-z0-9])(--[a-z][a-z0-9-]*)")


def test_help_lists_every_agent_flag_in_readme() -> None:
    runner = CliRunner()
    res = runner.invoke(app, ["run", "--help"])
    assert res.exit_code == 0
    help_text = ANSI_ESCAPE_RE.sub("", res.stdout)

    readme_lines = Path("README.md").read_text(encoding="utf-8").splitlines()
    readme_agent_flags: set[str] = set()
    in_cli_table = False
    for line in readme_lines:
        if line.startswith("## CLI Flags"):
            in_cli_table = True
        elif line.startswith("## ") and in_cli_table:
            in_cli_table = False

        # Skip uv's own `uv sync --extra dev` flag; check all `agent run` lines + CLI table
        if "uv sync" in line:
            continue
        if in_cli_table or "agent run" in line or "`--" in line:
            readme_agent_flags.update(FLAG_RE.findall(line))

    assert "--mock" in readme_agent_flags
    assert "--live" in readme_agent_flags
    assert "--step-delay" in readme_agent_flags
    for flag in sorted(readme_agent_flags):
        assert flag in help_text, f"Flag {flag} in README.md is missing from `agent run --help`"


def test_cli_mock_flag_works(tmp_path: Path) -> None:
    runner = CliRunner()
    ws = tmp_path / "ws"
    res = runner.invoke(
        app,
        ["run", "--mock", "--no-monitor", "--workspace", str(ws), "--date", "2026-11-27"],
    )
    assert res.exit_code == 0
    assert "[completed]" in res.stdout
    assert (ws / "briefs" / "2026-11-27.md").exists()
