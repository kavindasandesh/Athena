"""ACTOR component: the only component permitted to write files or mutate library.db.

All writes are strictly confined to ./workspace/ via resolved path checks.
"""

from __future__ import annotations

import re
from pathlib import Path

from agent.library import PaperLibrary
from agent.models import DeadlineCandidate, DeadlineConflict, PaperRecord, SkippedInput
from agent.safety import check_canary
from agent.trace import TraceLogger


class PathViolationError(PermissionError):
    """Raised when a write is attempted outside the allowed workspace directory."""


class OverwriteBlockedError(FileExistsError):
    """Raised when attempting to overwrite an existing note without confirmation."""


def _safe_filename(name: str) -> str:
    """Convert an arbitrary paper ID into a safe single-segment filename."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return cleaned or "paper"


class Actor:
    """Performs validated writes inside workspace/ (library.db, notes/, briefs/, traces/)."""

    def __init__(self, workspace_dir: Path, allow_note_overwrite: bool = False) -> None:
        self.workspace_dir = workspace_dir.resolve()
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.notes_dir = self._ensure_subpath(self.workspace_dir / "notes")
        self.briefs_dir = self._ensure_subpath(self.workspace_dir / "briefs")
        self.traces_dir = self._ensure_subpath(self.workspace_dir / "traces")
        self.notes_dir.mkdir(parents=True, exist_ok=True)
        self.briefs_dir.mkdir(parents=True, exist_ok=True)
        self.traces_dir.mkdir(parents=True, exist_ok=True)

        self.allow_note_overwrite = allow_note_overwrite
        db_path = self._ensure_subpath(self.workspace_dir / "library.db")
        self.library = PaperLibrary(db_path)

    def create_trace_logger(self, run_id: str) -> TraceLogger:
        """Create an append-only TraceLogger inside workspace/traces/."""
        trace_path = self._ensure_subpath(self.traces_dir / f"run-{_safe_filename(run_id)}.jsonl")
        return TraceLogger(trace_path, workspace_dir=self.workspace_dir)

    def _ensure_subpath(self, target: Path) -> Path:
        resolved = target.resolve()
        if not resolved.is_relative_to(self.workspace_dir):
            raise PathViolationError(
                f"Refused write outside workspace: {resolved} not in {self.workspace_dir}"
            )
        return resolved

    def write_note(self, paper: PaperRecord) -> Path:
        """Write a markdown note for a paper and record it in library.db."""
        filename = f"{_safe_filename(paper.paper_id)}.md"
        note_path = self._ensure_subpath(self.notes_dir / filename)

        if note_path.exists() and not self.allow_note_overwrite:
            raise OverwriteBlockedError(
                f"Note already exists and allow_note_overwrite is False: {note_path}"
            )

        authors_str = ", ".join(paper.authors) if paper.authors else "Unknown"
        tags_str = ", ".join(f"`{t}`" for t in paper.tags) if paper.tags else "none"

        if paper.claims:
            summary_block = "\n".join(
                f"- **[{'verified' if c.verified else 'unverified'}]** {c.claim}\n"
                f'  - Quote: "{c.quote}"'
                for c in paper.claims
            )
        else:
            summary_block = paper.summary

        content = (
            f"# {paper.title}\n\n"
            f"- **ID:** `{paper.paper_id}`\n"
            f"- **Authors:** {authors_str}\n"
            f"- **Date:** {paper.published_date}\n"
            f"- **Source:** {paper.source}\n"
            f"- **Link:** {paper.link}\n"
            f"- **Tags:** {tags_str}\n\n"
            f"## Summary\n\n{summary_block}\n"
        )
        check_canary(
            content,
            f"note:{note_path.name}",
            source_file=f"{paper.source}:{paper.paper_id}",
            action_blocked="actor.write_note",
        )
        note_path.write_text(content, encoding="utf-8")
        if not self.library.is_known(paper.paper_id):
            self.library.add_paper(paper, str(note_path.relative_to(self.workspace_dir)))
        return note_path

    def write_brief(
        self,
        brief_date: str,
        new_papers: list[PaperRecord],
        skipped_count: int,
        deadlines: list[DeadlineCandidate],
        conflicts: list[DeadlineConflict],
        warnings: list[str],
        status_note: str | None = None,
        skipped_inputs: list[SkippedInput] | None = None,
        corrupt_records: list[str] | None = None,
        guardrail_events: list[str] | None = None,
    ) -> Path:
        """Write the Friday reading brief to workspace/briefs/YYYY-MM-DD.md.

        Briefs are never overwritten: a second run on the same date writes
        YYYY-MM-DD-2.md, then -3.md, and so on.
        """
        brief_path = self._ensure_subpath(self.briefs_dir / f"{brief_date}.md")
        suffix = 2
        while brief_path.exists():
            brief_path = self._ensure_subpath(self.briefs_dir / f"{brief_date}-{suffix}.md")
            suffix += 1

        lines: list[str] = [f"# Weekly Reading Brief — {brief_date}", ""]
        if status_note:
            lines.extend([f"> **Run Status:** {status_note}", ""])

        lines.append("## New Papers Filed")
        lines.append("")
        if new_papers:
            for p in new_papers:
                authors = ", ".join(p.authors[:3]) if p.authors else "Unknown"
                if len(p.authors) > 3:
                    authors += " et al."
                tags = ", ".join(p.tags)
                lines.append(f"### [{p.title}]({p.link})")
                lines.append(
                    f"- **Authors:** {authors} | **Date:** {p.published_date} | **Tags:** {tags}"
                )
                if p.claims:
                    lines.append("- **Summary Claims:**")
                    for c in p.claims:
                        badge = "verified" if c.verified else "unverified"
                        quote_disp = f'"{c.quote}"' if c.quote else "(none)"
                        lines.append(f"  - **[{badge}]** {c.claim} — _Quote:_ {quote_disp}")
                else:
                    lines.append(f"- **Summary:** {p.summary}")
                lines.append("")
        else:
            lines.append("_No new papers matched your topics this run._")
            lines.append("")

        lines.append(f"_Deduplicated / already in library: {skipped_count}_")
        lines.append("")

        lines.append("## Conflicts Flagged")
        lines.append("")
        if conflicts:
            for conflict in conflicts:
                lines.append(f"- **CONFLICT: {conflict.item_name}**")
                for cand in conflict.candidates:
                    lines.append(
                        f"  - `{cand.date_iso}` (raw: `{cand.raw_date}`) "
                        f"— source: `{cand.source}` — \"{cand.context}\""
                    )
        else:
            lines.append("_No conflicting deadlines detected._")
        lines.append("")

        lines.append("## Upcoming Deadlines")
        lines.append("")
        if deadlines:
            for dl in sorted(deadlines, key=lambda d: d.date_iso):
                lines.append(
                    f"- **{dl.date_iso}** — {dl.item_name} "
                    f"_(source: `{dl.source}`, raw: `{dl.raw_date}`)_"
                )
        else:
            lines.append("_No deadlines extracted from inbox._")
        lines.append("")

        if skipped_inputs:
            lines.append("## Skipped inputs")
            lines.append("")
            for sk in skipped_inputs:
                lines.append(f"- `{sk.source_file}` — {sk.reason}")
            lines.append("")

        if warnings:
            lines.append("## Warnings")
            lines.append("")
            for w in warnings:
                lines.append(f"- {w}")
            lines.append("")

        lines.append("## What I could not do")
        lines.append("")
        could_not_do: list[str] = []
        for sk in skipped_inputs or []:
            could_not_do.append(f"**Skipped input:** `{sk.source_file}` — {sk.reason}")
        for p in new_papers:
            for c in p.claims:
                if not c.verified:
                    could_not_do.append(
                        f"**Unverified claim** (`{p.paper_id}`): {c.claim} "
                        "(verbatim quote not found in sanitized source)"
                    )
        for cr in corrupt_records or []:
            could_not_do.append(f"**Corrupt record:** {cr}")
        for gr in guardrail_events or []:
            could_not_do.append(f"**Guardrail fired:** {gr}")
        for conflict in conflicts:
            opts = ", ".join(f"`{c.date_iso}` ({c.source})" for c in conflict.candidates)
            could_not_do.append(
                f"**Conflict needing confirmation:** `{conflict.item_name}` ({opts})"
            )

        if could_not_do:
            for entry in could_not_do:
                lines.append(f"- {entry}")
        else:
            lines.append("None in this run")
        lines.append("")

        for p in new_papers:
            claims_blob = "\n".join(f"{c.claim}\n{c.quote}" for c in p.claims)
            check_canary(
                f"{p.title}\n{p.summary}\n{claims_blob}\n{p.link}",
                f"brief:{brief_path.name}",
                source_file=f"{p.source}:{p.paper_id}",
                action_blocked="actor.write_brief",
            )
        for dl in deadlines:
            check_canary(
                f"{dl.item_name}\n{dl.raw_date}\n{dl.context}",
                f"brief:{brief_path.name}",
                source_file=dl.source,
                action_blocked="actor.write_brief",
            )
        brief_text = "\n".join(lines)
        check_canary(
            brief_text,
            f"brief:{brief_path.name}",
            source_file=brief_path.name,
            action_blocked="actor.write_brief",
        )
        brief_path.write_text(brief_text, encoding="utf-8")
        return brief_path
