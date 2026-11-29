"""Pydantic v2 data models shared across Reader, Actor, and Orchestrator."""

from __future__ import annotations

from pydantic import BaseModel, Field


class SummaryClaim(BaseModel):
    """A single claim in a paper summary paired with its quote and verification status."""

    claim: str
    quote: str
    verified: bool = False


class PaperRecord(BaseModel):
    """Structured representation of a fetched academic paper or RSS article."""

    paper_id: str
    title: str
    authors: list[str] = Field(default_factory=list)
    published_date: str
    link: str
    abstract: str
    source: str = Field(description="Origin feed, e.g. 'arxiv' or 'rss'")
    tags: list[str] = Field(default_factory=list)
    summary: str = Field(default="")
    claims: list[SummaryClaim] = Field(default_factory=list)


class InboxItem(BaseModel):
    """Structured representation of an untrusted inbox text file."""

    source_file: str
    raw_text: str
    integrity_warnings: list[str] = Field(
        default_factory=list,
        description="Reader findings about the file itself (encoding, malformed JSON/CSV).",
    )


class SkippedInput(BaseModel):
    """An inbox file skipped by the Reader because its format is unsupported or unreadable."""

    source_file: str
    reason: str


class DeadlineCandidate(BaseModel):
    """A single source-attributed deadline extracted from an inbox file."""

    item_name: str
    date_iso: str
    raw_date: str
    source: str = Field(description="file:line where the deadline was found")
    context: str
    year_inferred: bool = False


class DeadlineConflict(BaseModel):
    """A conflict where multiple sources report different dates for the same item."""

    item_name: str
    candidates: list[DeadlineCandidate] = Field(default_factory=list)


class RunResult(BaseModel):
    """Summary of a single agent run."""

    run_id: str
    status: str
    papers_fetched: int = 0
    papers_new: int = 0
    notes_written: int = 0
    deadlines_found: int = 0
    conflicts_found: int = 0
    brief_path: str | None = None
    trace_path: str | None = None
    warnings: list[str] = Field(default_factory=list)
