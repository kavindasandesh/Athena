"""ORCHESTRATOR: coordinates Reader, LLMClient, and Actor in deterministic order."""

from __future__ import annotations

from datetime import datetime, timezone

from agent.actor import Actor
from agent.config import AgentConfig
from agent.llm import LLMClient, MockLLM
from agent.models import PaperRecord, RunResult
from agent.reader import Reader


class Orchestrator:
    """Runs the Weekly Reading Brief pipeline end-to-end."""

    def __init__(
        self,
        config: AgentConfig,
        llm: LLMClient | None = None,
    ) -> None:
        self.config = config
        self.reader = Reader(config)
        self.actor = Actor(
            config.workspace_dir,
            allow_note_overwrite=config.allow_note_overwrite,
        )
        self.llm = llm or MockLLM()

    def run(self, brief_date: str | None = None) -> RunResult:
        """Execute one scheduled reading brief run."""
        now = datetime.now(timezone.utc)
        run_id = now.strftime("%Y%m%dT%H%M%SZ")
        target_date = brief_date or now.strftime("%Y-%m-%d")

        warnings: list[str] = []

        # 1. Fetch papers from arXiv and RSS via Reader
        arxiv_papers = self.reader.fetch_arxiv()
        rss_papers = self.reader.fetch_rss()

        # Combine and dedupe within the batch by paper_id
        seen_in_batch: set[str] = set()
        fetched: list[PaperRecord] = []
        for p in arxiv_papers + rss_papers:
            if p.paper_id not in seen_in_batch:
                seen_in_batch.add(p.paper_id)
                fetched.append(p)

        # 2. Dedupe against SQLite library
        new_papers: list[PaperRecord] = []
        skipped = 0
        for p in fetched:
            if self.actor.library.is_known(p.paper_id):
                skipped += 1
            else:
                new_papers.append(p)

        # 3. Summarize and file notes via Actor
        filed_papers: list[PaperRecord] = []
        for p in new_papers:
            p.summary = self.llm.summarize(p.abstract)
            self.actor.write_note(p)
            filed_papers.append(p)

        # 4. Read inbox files (deadline & conflict parsing added in Phase 4)
        _inbox_items = self.reader.read_inbox()

        # 5. Write Friday reading brief
        brief_path = self.actor.write_brief(
            brief_date=target_date,
            new_papers=filed_papers,
            skipped_count=skipped,
            deadlines=[],
            conflicts=[],
            warnings=warnings,
        )

        return RunResult(
            run_id=run_id,
            status="completed",
            papers_fetched=len(fetched),
            papers_new=len(filed_papers),
            notes_written=len(filed_papers),
            deadlines_found=0,
            conflicts_found=0,
            brief_path=str(brief_path),
            warnings=warnings,
        )
