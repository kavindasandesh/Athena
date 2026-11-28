"""Phase 4 tests: deterministic deadline extraction and conflict detection."""

from __future__ import annotations

from pathlib import Path

from agent.config import AgentConfig
from agent.deadlines import detect_deadline_conflicts, extract_deadlines
from agent.models import InboxItem
from agent.orchestrator import Orchestrator


def test_extract_deadlines_and_flag_conflicts() -> None:
    items = [
        InboxItem(
            source_file="lecture_08_notes.txt",
            raw_text=(
                "Lecture 08 — Nov 24, 2026\n"
                "- Problem Set 3 deadline: 2026-12-04.\n"
                "- Reading Response 5 due: December 8, 2026.\n"
            ),
        ),
        InboxItem(
            source_file="seminar_transcript.txt",
            raw_text=(
                'TA: "Problem Set 3 extended deadline to December 6, 2026."\n'
                'TA: "Midterm Project Proposal is due 2026-12-11."\n'
            ),
        ),
    ]

    deadlines = extract_deadlines(items)
    assert len(deadlines) == 4
    # Header date Nov 24, 2026 should not be extracted as a deadline
    assert all(d.date_iso != "2026-11-24" for d in deadlines)

    conflicts = detect_deadline_conflicts(deadlines)
    assert len(conflicts) == 1
    assert conflicts[0].item_name.lower() == "problem set 3"
    sources = {c.source for c in conflicts[0].candidates}
    dates = {c.date_iso for c in conflicts[0].candidates}
    assert sources == {"lecture_08_notes.txt", "seminar_transcript.txt"}
    assert dates == {"2026-12-04", "2026-12-06"}


def test_end_to_end_inbox_conflict_in_brief(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    config = AgentConfig(
        mock_mode=True,
        workspace_dir=workspace,
        inbox_dir=Path("inbox"),
        fixtures_dir=Path("fixtures"),
    )
    result = Orchestrator(config=config).run(brief_date="2026-11-27")
    assert result.status == "completed"
    assert result.deadlines_found >= 4
    assert result.conflicts_found == 1

    brief_text = Path(result.brief_path).read_text(encoding="utf-8")
    assert "CONFLICT: Problem Set 3" in brief_text
    assert "lecture_08_notes.txt" in brief_text
    assert "seminar_transcript.txt" in brief_text
    assert "2026-12-04" in brief_text
    assert "2026-12-06" in brief_text
