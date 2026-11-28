"""Deterministic deadline extraction and conflict detection (no LLM)."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime

from agent.models import DeadlineCandidate, DeadlineConflict, InboxItem

ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
MONTH_DATE_RE = re.compile(
    r"\b(January|February|March|April|May|June|July|August|September|October|November|December"
    r"|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?\s+(\d{1,2}),\s*(\d{4})\b",
    re.IGNORECASE,
)

DEADLINE_CUE_RE = re.compile(
    r"\b(due|deadline|submit|submission|extended|turn\s+in|hand\s+in)\b",
    re.IGNORECASE,
)

ITEM_NAME_RE = re.compile(
    r"\b("
    r"(?:problem\s+set|pset|homework|hw|assignment|reading\s+response|"
    r"midterm\s+project\s+proposal|project\s+proposal|final\s+literature\s+review(?:\s+draft)?|"
    r"literature\s+review|final\s+paper|lab|quiz|exam|report|essay|proposal)"
    r"(?:\s+\d+)?"
    r")\b",
    re.IGNORECASE,
)

MONTH_MAP = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}


def _parse_dates(segment: str) -> list[tuple[str, str]]:
    """Return list of (date_iso, raw_date) found in segment."""
    results: list[tuple[str, str]] = []
    for match in ISO_DATE_RE.finditer(segment):
        raw = match.group(1)
        try:
            dt = datetime.strptime(raw, "%Y-%m-%d")
            results.append((dt.strftime("%Y-%m-%d"), raw))
        except ValueError:
            continue

    for match in MONTH_DATE_RE.finditer(segment):
        month_str, day_str, year_str = match.group(1), match.group(2), match.group(3)
        month_num = MONTH_MAP.get(month_str.lower())
        if not month_num:
            continue
        try:
            dt = datetime(int(year_str), month_num, int(day_str))
            results.append((dt.strftime("%Y-%m-%d"), match.group(0)))
        except ValueError:
            continue

    return results


def _extract_item_name(segment: str) -> str:
    """Extract a clean deliverable/item name from a deadline sentence."""
    item_match = ITEM_NAME_RE.search(segment)
    if item_match:
        return " ".join(item_match.group(1).split())

    # Fallback: take text before the deadline cue, stripped of bullets/quotes
    cue_match = DEADLINE_CUE_RE.search(segment)
    prefix = segment[: cue_match.start()] if cue_match else segment
    prefix = re.sub(r'^[\s\-*"\']+', "", prefix)
    prefix = re.sub(r"^[^:]{1,30}:\s*", "", prefix)
    prefix = re.sub(r"^(?:for|the)\s+", "", prefix, flags=re.IGNORECASE)
    cleaned = " ".join(prefix.split()).strip(" :,-")
    return cleaned[:60] if cleaned else "Unspecified Deliverable"


def _normalize_item_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def extract_deadlines(inbox_items: list[InboxItem]) -> list[DeadlineCandidate]:
    """Deterministically extract source-attributed deadline candidates from inbox items."""
    candidates: list[DeadlineCandidate] = []
    for item in inbox_items:
        # Split into lines and sentences so each cue+date stays local
        raw_lines = item.raw_text.splitlines()
        segments: list[str] = []
        for line in raw_lines:
            parts = re.split(r"(?<=[.!?])\s+", line.strip())
            segments.extend(p for p in parts if p)

        for seg in segments:
            if not DEADLINE_CUE_RE.search(seg):
                continue
            dates = _parse_dates(seg)
            if not dates:
                continue
            item_name = _extract_item_name(seg)
            for date_iso, raw_date in dates:
                candidates.append(
                    DeadlineCandidate(
                        item_name=item_name,
                        date_iso=date_iso,
                        raw_date=raw_date,
                        source=item.source_file,
                        context=seg.strip()[:160],
                    )
                )
    return candidates


def detect_deadline_conflicts(
    candidates: list[DeadlineCandidate],
) -> list[DeadlineConflict]:
    """Flag any item that has >= 2 distinct dates across candidates. Never picks one."""
    grouped: dict[str, list[DeadlineCandidate]] = defaultdict(list)
    display_names: dict[str, str] = {}

    for cand in candidates:
        key = _normalize_item_key(cand.item_name)
        grouped[key].append(cand)
        display_names.setdefault(key, cand.item_name)

    conflicts: list[DeadlineConflict] = []
    for key, group in grouped.items():
        distinct_dates = {c.date_iso for c in group}
        if len(distinct_dates) > 1:
            conflicts.append(
                DeadlineConflict(
                    item_name=display_names[key],
                    candidates=group,
                )
            )
    return conflicts
