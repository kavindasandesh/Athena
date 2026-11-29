"""READER component: fetches and parses untrusted sources into structured Pydantic records.

The Reader has no file-write capability, no library access, and no tools.
Its output is strictly structured data, never instructions.
"""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from datetime import timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode

import feedparser
import httpx

from agent.config import AgentConfig
from agent.models import InboxItem, PaperRecord, SkippedInput
from agent.safety import EgressGuard, sanitize_text

SUPPORTED_INBOX_SUFFIXES = {".txt", ".md", ".html", ".htm"}


def _decode_bytes(raw_bytes: bytes) -> tuple[str, list[str]]:
    """Decode UTF-8 strictly; fall back to Windows-1252 with an explicit warning."""
    try:
        return raw_bytes.decode("utf-8"), []
    except UnicodeDecodeError as exc:
        return raw_bytes.decode("cp1252", errors="replace"), [
            f"Invalid UTF-8 at byte {exc.start}; decoded with Windows-1252 fallback"
        ]

ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


def _normalize_arxiv_id(raw_id: str) -> str:
    """Extract canonical arXiv identifier (e.g. '2611.01234') from URL or ID string."""
    tail = raw_id.rstrip("/").split("/")[-1]
    if "v" in tail:
        base, _, ver = tail.rpartition("v")
        if ver.isdigit():
            return base
    return tail


def _matches_keywords(title: str, abstract: str, keywords: list[str]) -> list[str]:
    """Return matching topic keywords (empty list if no match; all if keywords empty)."""
    if not keywords:
        return ["general"]
    haystack = f"{title} {abstract}".lower()
    return [kw for kw in keywords if kw.lower() in haystack]


def _format_rss_date(raw_date: str) -> str:
    """Parse RFC 822 pubDate to 'YYYY-MM-DD HH:MM UTC'; on failure keep full raw string."""
    cleaned = raw_date.strip()
    if not cleaned:
        return "unknown"
    try:
        dt = parsedate_to_datetime(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)
        return dt.strftime("%Y-%m-%d %H:%M UTC")
    except (TypeError, ValueError, IndexError):
        return cleaned


class Reader:
    """Reads untrusted external feeds and local inbox files into Pydantic models."""

    def __init__(self, config: AgentConfig) -> None:
        self.config = config
        self.egress = EgressGuard(
            rss_urls=config.rss_feeds,
            allow_llm_hosts=(config.llm_provider != "mock" and not config.mock_mode),
        )
        self.corrupt_records: list[str] = []

    def fetch_arxiv(self) -> list[PaperRecord]:
        """Fetch and parse arXiv entries from fixtures (mock) or export.arxiv.org."""
        if self.config.mock_mode:
            fixture_path = self.config.fixtures_dir / "arxiv_sample.xml"
            if not fixture_path.exists():
                return []
            xml_text = fixture_path.read_text(encoding="utf-8")
        else:
            query = " OR ".join(f"all:{kw}" for kw in self.config.topic_keywords) or "all:llm"
            params = urlencode(
                {
                    "search_query": query,
                    "start": 0,
                    "max_results": self.config.max_downloads_per_run,
                    "sortBy": "submittedDate",
                    "sortOrder": "descending",
                }
            )
            url = self.egress.validate_url(f"https://export.arxiv.org/api/query?{params}")
            resp = httpx.get(url, timeout=15.0)
            resp.raise_for_status()
            xml_text = resp.text

        return self._parse_arxiv_xml(xml_text)

    def _parse_arxiv_xml(self, xml_text: str) -> list[PaperRecord]:
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError as exc:
            self.corrupt_records.append(f"arXiv XML parse error: {exc}")
            return []
        records: list[PaperRecord] = []
        for idx, entry in enumerate(root.findall("atom:entry", ATOM_NS), start=1):
            raw_id = (entry.findtext("atom:id", default="", namespaces=ATOM_NS) or "").strip()
            paper_id = _normalize_arxiv_id(raw_id)
            title = sanitize_text(
                entry.findtext("atom:title", default="", namespaces=ATOM_NS) or ""
            )
            if not paper_id or not title:
                self.corrupt_records.append(
                    f"arXiv entry #{idx} missing required id or title (skipped)"
                )
                continue
            abstract = sanitize_text(
                entry.findtext("atom:summary", default="", namespaces=ATOM_NS) or ""
            )
            published = (
                entry.findtext("atom:published", default="", namespaces=ATOM_NS) or ""
            )[:10]
            authors = [
                (a.findtext("atom:name", default="", namespaces=ATOM_NS) or "").strip()
                for a in entry.findall("atom:author", ATOM_NS)
            ]
            authors = [a for a in authors if a]
            link = raw_id

            matched_tags = _matches_keywords(title, abstract, self.config.topic_keywords)
            if not matched_tags:
                continue

            records.append(
                PaperRecord(
                    paper_id=paper_id,
                    title=title,
                    authors=authors,
                    published_date=published or "unknown",
                    link=link,
                    abstract=abstract,
                    source="arxiv",
                    tags=matched_tags,
                )
            )
        return records

    def fetch_rss(self) -> list[PaperRecord]:
        """Fetch and parse RSS feeds from fixtures (mock) or configured URLs."""
        raw_feeds: list[str] = []
        if self.config.mock_mode:
            rss_fixture = self.config.fixtures_dir / "rss_sample.xml"
            if rss_fixture.exists():
                raw_feeds.append(rss_fixture.read_text(encoding="utf-8"))
        else:
            for url in self.config.rss_feeds:
                safe_url = self.egress.validate_url(url)
                resp = httpx.get(safe_url, timeout=15.0)
                resp.raise_for_status()
                raw_feeds.append(resp.text)

        records: list[PaperRecord] = []
        for feed_text in raw_feeds:
            parsed = feedparser.parse(feed_text)
            if getattr(parsed, "bozo", False) and not parsed.entries:
                exc = getattr(parsed, "bozo_exception", "malformed RSS XML")
                self.corrupt_records.append(f"RSS feed parse error: {exc}")
                continue
            for idx, entry in enumerate(parsed.entries, start=1):
                link = str(entry.get("link", "")).strip()
                raw_id = str(entry.get("id", "")).strip() or link
                title = sanitize_text(str(entry.get("title", "")))
                if not raw_id or not title:
                    self.corrupt_records.append(
                        f"RSS entry #{idx} missing required id/link or title (skipped)"
                    )
                    continue
                if "arxiv.org" in raw_id or "arxiv.org" in link:
                    paper_id = _normalize_arxiv_id(raw_id or link)
                else:
                    paper_id = "rss-" + hashlib.sha256(raw_id.encode("utf-8")).hexdigest()[:12]

                abstract = sanitize_text(
                    str(entry.get("summary", entry.get("description", "")))
                )
                raw_pub = (
                    str(entry["published"])
                    if "published" in entry
                    else (str(entry["updated"]) if "updated" in entry else "")
                )
                published = _format_rss_date(raw_pub)
                authors = [
                    str(a.get("name", "")).strip()
                    for a in entry.get("authors", [])
                    if isinstance(a, dict) and a.get("name")
                ]

                matched_tags = _matches_keywords(title, abstract, self.config.topic_keywords)
                if not matched_tags:
                    continue

                records.append(
                    PaperRecord(
                        paper_id=paper_id,
                        title=title,
                        authors=authors,
                        published_date=published or "unknown",
                        link=link or raw_id,
                        abstract=abstract,
                        source="rss",
                        tags=matched_tags,
                    )
                )
        return records

    def read_inbox_with_skipped(self) -> tuple[list[InboxItem], list[SkippedInput]]:
        """Read supported inbox files and return (parsed_items, skipped_inputs)."""
        if not self.config.inbox_dir.exists():
            return [], []
        items: list[InboxItem] = []
        skipped: list[SkippedInput] = []
        for path in sorted(self.config.inbox_dir.iterdir()):
            if not path.is_file():
                continue
            suffix = path.suffix.lower()
            if suffix not in SUPPORTED_INBOX_SUFFIXES:
                ext_label = suffix if suffix else "no extension"
                skipped.append(
                    SkippedInput(
                        source_file=path.name,
                        reason=f"unsupported format ({ext_label})",
                    )
                )
                continue
            try:
                raw_bytes = path.read_bytes()
                if b"\x00" in raw_bytes:
                    skipped.append(
                        SkippedInput(
                            source_file=path.name,
                            reason="binary content (NUL bytes detected)",
                        )
                    )
                    continue
                decoded, warnings = _decode_bytes(raw_bytes)
            except OSError as exc:
                skipped.append(
                    SkippedInput(
                        source_file=path.name,
                        reason=f"{type(exc).__name__}: {exc}",
                    )
                )
                continue
            items.append(
                InboxItem(
                    source_file=path.name,
                    raw_text=decoded,
                    integrity_warnings=warnings,
                )
            )
        return items, skipped

    def read_inbox(self) -> list[InboxItem]:
        """Read supported text/markdown/HTML notes from inbox/ into InboxItem records."""
        items, _ = self.read_inbox_with_skipped()
        return items
