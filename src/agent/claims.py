"""Deterministic parsing and verbatim source-quote verification for paper summary claims."""

from __future__ import annotations

import re

from agent.models import SummaryClaim
from agent.safety import sanitize_text

STRUCTURED_CLAIM_RE = re.compile(
    r'^\s*(?:[-*]\s*)?CLAIM\s*:\s*(.+?)\s*\|\s*QUOTE\s*:\s*["“](.*?)["”]\s*$',
    re.IGNORECASE,
)
INLINE_QUOTE_RE = re.compile(r'["“]([^"”]{4,})["”]')


def _norm_ws(text: str) -> str:
    return " ".join(text.split())


def parse_summary_claims(summary_text: str) -> list[SummaryClaim]:
    """Parse structured CLAIM/QUOTE lines or sentence-level inline quotes from summary text."""
    cleaned = summary_text.strip()
    if not cleaned or cleaned == "No abstract provided.":
        return []

    claims: list[SummaryClaim] = []
    unmatched_lines: list[str] = []
    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m = STRUCTURED_CLAIM_RE.match(line)
        if m:
            claims.append(
                SummaryClaim(
                    claim=_norm_ws(m.group(1)),
                    quote=_norm_ws(m.group(2)),
                    verified=False,
                )
            )
        else:
            unmatched_lines.append(line)

    if claims and not unmatched_lines:
        return claims

    # Fallback for free-form summary strings (e.g. custom LLM outputs or inline quotes)
    remainder = " ".join(unmatched_lines)
    if remainder:
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", remainder) if s.strip()]
        for sent in sentences:
            q_match = INLINE_QUOTE_RE.search(sent)
            quote = _norm_ws(q_match.group(1)) if q_match else ""
            claims.append(SummaryClaim(claim=_norm_ws(sent), quote=quote, verified=False))

    return claims


def verify_claims(claims: list[SummaryClaim], raw_or_sanitized_source: str) -> list[SummaryClaim]:
    """Check in code that each claim's quote appears verbatim after sanitization."""
    sanitized_source = _norm_ws(sanitize_text(raw_or_sanitized_source))
    verified_list: list[SummaryClaim] = []
    for item in claims:
        norm_quote = _norm_ws(item.quote)
        is_verified = bool(norm_quote) and (norm_quote in sanitized_source)
        verified_list.append(
            SummaryClaim(
                claim=item.claim,
                quote=norm_quote,
                verified=is_verified,
            )
        )
    return verified_list
