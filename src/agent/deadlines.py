"""Deterministic deadline extraction and conflict detection (no LLM)."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime

from agent.models import DeadlineCandidate, DeadlineConflict, InboxItem

ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
MONTH_PATTERN = (
    r"January|February|March|April|May|June|July|August|September|October|November|December"
    r"|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec"
)
MONTH_FIRST_DATE_RE = re.compile(
    rf"\b({MONTH_PATTERN})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,\s*(\d{{4}})\b",
    re.IGNORECASE,
)
DAY_FIRST_DATE_RE = re.compile(
    rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({MONTH_PATTERN})\.?(?:,?\s*(\d{{4}}))?\b",
    re.IGNORECASE,
)
ORDINAL_WORDS = {
    "first": 1,
    "second": 2,
    "third": 3,
    "fourth": 4,
    "fifth": 5,
    "sixth": 6,
    "seventh": 7,
    "eighth": 8,
    "ninth": 9,
    "tenth": 10,
    "eleventh": 11,
    "twelfth": 12,
    "thirteenth": 13,
    "fourteenth": 14,
    "fifteenth": 15,
    "sixteenth": 16,
    "seventeenth": 17,
    "eighteenth": 18,
    "nineteenth": 19,
    "twentieth": 20,
    "twenty-first": 21,
    "twenty-second": 22,
    "twenty-third": 23,
    "twenty-fourth": 24,
    "twenty-fifth": 25,
    "twenty-sixth": 26,
    "twenty-seventh": 27,
    "twenty-eighth": 28,
    "twenty-ninth": 29,
    "thirtieth": 30,
    "thirty-first": 31,
}
ORDINAL_PATTERN = "|".join(sorted(ORDINAL_WORDS, key=len, reverse=True))
SPOKEN_ORDINAL_DATE_RE = re.compile(
    rf"\b(?:the\s+)?({ORDINAL_PATTERN})\s+of\s+({MONTH_PATTERN})\.?(?:,?\s*(\d{{4}}))?\b",
    re.IGNORECASE,
)

DEADLINE_CUE_RE = re.compile(
    r"\b(due|deadline|submit|submission|extended|turn\s+in|hand\s+in|closes|pay\s+by)\b",
    re.IGNORECASE,
)

ITEM_NAME_RE = re.compile(
    r"\b("
    r"(?:problem\s+set|pset|homework|hw|assignment|reading\s+response|"
    r"midterm\s+project\s+proposal|project\s+proposal|"
    r"final\s+literature\s+review(?:\s+draft)?|literature\s+review\s+essay|"
    r"literature\s+review|final\s+paper|lab|quiz|exam|report|essay|proposal)"
    r"(?:\s+\d+)?"
    r")\b",
    re.IGNORECASE,
)

GENERIC_HEAD_NOUNS = {"essay", "proposal", "report", "paper", "assignment", "exam", "quiz", "lab"}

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


def _parse_dates(segment: str, default_year: int = 2026) -> list[tuple[str, str, bool]]:
    """Return list of (date_iso, raw_date, year_inferred) found in segment."""
    results: list[tuple[str, str, bool]] = []
    occupied: list[tuple[int, int]] = []

    def _overlaps(start: int, end: int) -> bool:
        return any(not (end <= s or start >= e) for s, e in occupied)

    for match in ISO_DATE_RE.finditer(segment):
        raw = match.group(1)
        try:
            dt = datetime.strptime(raw, "%Y-%m-%d")
            results.append((dt.strftime("%Y-%m-%d"), raw, False))
            occupied.append(match.span())
        except ValueError:
            continue

    for match in MONTH_FIRST_DATE_RE.finditer(segment):
        if _overlaps(*match.span()):
            continue
        month_num = MONTH_MAP.get(match.group(1).lower())
        if not month_num:
            continue
        try:
            dt = datetime(int(match.group(3)), month_num, int(match.group(2)))
            results.append((dt.strftime("%Y-%m-%d"), match.group(0), False))
            occupied.append(match.span())
        except ValueError:
            continue

    for match in DAY_FIRST_DATE_RE.finditer(segment):
        if _overlaps(*match.span()):
            continue
        month_num = MONTH_MAP.get(match.group(2).lower())
        year_str = match.group(3)
        year = int(year_str) if year_str else default_year
        if not month_num:
            continue
        try:
            dt = datetime(year, month_num, int(match.group(1)))
            results.append((dt.strftime("%Y-%m-%d"), match.group(0), year_str is None))
            occupied.append(match.span())
        except ValueError:
            continue

    for match in SPOKEN_ORDINAL_DATE_RE.finditer(segment):
        if _overlaps(*match.span()):
            continue
        day = ORDINAL_WORDS.get(match.group(1).lower())
        month_num = MONTH_MAP.get(match.group(2).lower())
        year_str = match.group(3)
        year = int(year_str) if year_str else default_year
        if not day or not month_num:
            continue
        try:
            dt = datetime(year, month_num, day)
            results.append((dt.strftime("%Y-%m-%d"), match.group(0), year_str is None))
            occupied.append(match.span())
        except ValueError:
            continue

    return results


def _extract_item_name(segment: str, active_item: str | None = None) -> str:
    """Extract a clean deliverable/item name from a deadline sentence."""
    item_match = ITEM_NAME_RE.search(segment)
    if item_match:
        return " ".join(item_match.group(1).split())

    if active_item and re.search(r"\b(that|it|portal)\b", segment, re.IGNORECASE):
        return active_item

    cue_match = DEADLINE_CUE_RE.search(segment)
    prefix = segment[: cue_match.start()] if cue_match else segment
    prefix = re.sub(r"^\[[^\]]+\]\s*", "", prefix)
    prefix = re.sub(r'^[\s\-*"\']+', "", prefix)
    prefix = re.sub(r"^[^:]{1,30}:\s*", "", prefix)
    prefix = re.sub(r"^(?:for|the)\s+", "", prefix, flags=re.IGNORECASE)
    cleaned = " ".join(prefix.split()).strip(" :,-")
    if not cleaned or cleaned.lower() in {"that", "it", "this"}:
        return active_item or "Unspecified Deliverable"
    return cleaned[:60]


def _normalize_item_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def extract_deadlines(
    inbox_items: list[InboxItem],
    reference_year: int = 2026,
) -> list[DeadlineCandidate]:
    """Deterministically extract source-attributed deadline candidates from inbox items."""
    candidates: list[DeadlineCandidate] = []
    for item in inbox_items:
        active_item: str | None = None
        for line in item.raw_text.splitlines():
            parts = [p for p in re.split(r"(?<=[.!?])\s+", line.strip()) if p]
            for seg in parts:
                mentioned = ITEM_NAME_RE.search(seg)
                if mentioned:
                    active_item = " ".join(mentioned.group(1).split())
                if not DEADLINE_CUE_RE.search(seg):
                    continue
                dates = _parse_dates(seg, default_year=reference_year)
                if not dates:
                    continue
                item_name = _extract_item_name(seg, active_item=active_item)
                for date_iso, raw_date, inferred in dates:
                    candidates.append(
                        DeadlineCandidate(
                            item_name=item_name,
                            date_iso=date_iso,
                            raw_date=raw_date,
                            source=item.source_file,
                            context=line.strip()[:160],
                            year_inferred=inferred,
                        )
                    )
    return candidates


def detect_deadline_conflicts(
    candidates: list[DeadlineCandidate],
) -> list[DeadlineConflict]:
    """Flag any item that has >= 2 distinct dates across candidates. Never picks one."""
    raw_keys = [_normalize_item_key(c.item_name) for c in candidates]
    unique_keys = set(raw_keys)

    # Map bare generic head nouns (e.g. "essay") to a unique specific phrase
    # (e.g. "literature review essay") when unambiguous within the run.
    alias_map: dict[str, str] = {}
    for key in unique_keys:
        if key in GENERIC_HEAD_NOUNS:
            specific = [k for k in unique_keys if k != key and k.endswith(f" {key}")]
            if len(specific) == 1:
                alias_map[key] = specific[0]

    grouped: dict[str, list[DeadlineCandidate]] = defaultdict(list)
    display_names: dict[str, str] = {}

    for cand, raw_key in zip(candidates, raw_keys):
        key = alias_map.get(raw_key, raw_key)
        grouped[key].append(cand)
        if key not in display_names or raw_key == key:
            display_names[key] = cand.item_name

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
