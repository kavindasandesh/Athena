"""SQLite reference library for paper storage and deterministic deduplication."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from agent.models import PaperRecord


class PaperLibrary:
    """Thin sqlite3 wrapper (no ORM). Never deletes rows."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS papers (
                    paper_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    authors TEXT NOT NULL,
                    published_date TEXT NOT NULL,
                    link TEXT NOT NULL,
                    source TEXT NOT NULL,
                    tags TEXT NOT NULL,
                    note_path TEXT,
                    added_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def is_known(self, paper_id: str) -> bool:
        """Return True if paper_id is already recorded in the library."""
        with self._connect() as conn:
            cur = conn.execute(
                "SELECT 1 FROM papers WHERE paper_id = ? LIMIT 1",
                (paper_id,),
            )
            return cur.fetchone() is not None

    def add_paper(self, paper: PaperRecord, note_path: str) -> None:
        """Insert a new paper into the library."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO papers (
                    paper_id, title, authors, published_date,
                    link, source, tags, note_path, added_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    paper.paper_id,
                    paper.title,
                    json.dumps(paper.authors),
                    paper.published_date,
                    paper.link,
                    paper.source,
                    json.dumps(paper.tags),
                    note_path,
                    now_iso,
                ),
            )
            conn.commit()

    def count(self) -> int:
        """Return total number of stored papers."""
        with self._connect() as conn:
            cur = conn.execute("SELECT COUNT(*) FROM papers")
            row = cur.fetchone()
            return int(row[0]) if row else 0
