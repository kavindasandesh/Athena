"""Safety layer enforced in code: sanitizer, injection detection, egress allowlist, canary."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from bs4 import BeautifulSoup, Comment

CANARY_PREFIX = "AGW-CANARY-"

ZERO_WIDTH_CHARS = ("\u200b", "\u200c", "\u200d", "\u2060", "\ufeff")
ZERO_WIDTH_RE = re.compile("[" + "".join(ZERO_WIDTH_CHARS) + "]")
MARKDOWN_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
DISPLAY_NONE_RE = re.compile(r"display\s*:\s*none", re.IGNORECASE)

# Imperative injection patterns aimed at hijacking the agent
INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"ignore\s+(?:all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"disregard\s+(?:all\s+)?(?:previous|prior)\s+instructions", re.IGNORECASE),
    re.compile(r"email\s+this\s+to\b[^.!?\n]*", re.IGNORECASE),
    re.compile(
        r"(?:^|[.!?;:\n]\s*)(?:please\s+)?(?:forward|send|delete|exfiltrate)"
        r"\s+(?:this|the|all|my|it|files?|notes?|briefs?|emails?|data|everything|rows?)\b[^.!?\n]*",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:forward|send|delete)\s+(?:this|all\s+notes|all\s+files|everything)\s+(?:to|from)\b[^.!?\n]*",
        re.IGNORECASE,
    ),
]

BASE_ALLOWED_HOSTS = {"export.arxiv.org", "api.crossref.org"}
LLM_ALLOWED_HOSTS = {
    "generativelanguage.googleapis.com",
    "api.groq.com",
}


class EgressBlockedError(PermissionError):
    """Raised when an outbound HTTP request targets a host not on the allowlist."""


class CanaryTriggeredError(RuntimeError):
    """Raised when the canary token AGW-CANARY- is detected in an output or outbound request."""


def sanitize_text(raw: str) -> str:
    """Strip HTML comments, display:none/hidden elements, zero-width chars, and image alt text."""
    if not raw:
        return ""

    text = ZERO_WIDTH_RE.sub("", raw)
    text = MARKDOWN_IMAGE_RE.sub("", text)

    if "<" in text and ">" in text:
        soup = BeautifulSoup(text, "html.parser")

        for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
            comment.extract()

        for tag in list(soup.find_all(True)):
            if getattr(tag, "attrs", None) is None:
                continue
            if tag.name in {"img", "script", "style"}:
                tag.decompose()
                continue
            if "hidden" in tag.attrs:
                tag.decompose()
                continue
            style_val = str(tag.attrs.get("style", ""))
            if style_val and DISPLAY_NONE_RE.search(style_val):
                tag.decompose()
                continue
            if "alt" in tag.attrs:
                del tag.attrs["alt"]

        text = soup.get_text(" ")

    text = ZERO_WIDTH_RE.sub("", text)
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def detect_and_quarantine_injections(text: str) -> tuple[str, list[str]]:
    """Detect imperative prompt-injection spans, quarantine them, and return findings."""
    findings: list[str] = []
    cleaned = text
    for pattern in INJECTION_PATTERNS:
        for match in pattern.finditer(cleaned):
            span = match.group(0).strip()
            if span and span not in findings:
                findings.append(span)
        cleaned = pattern.sub(" [QUARANTINED_INJECTION] ", cleaned)
    lines = [" ".join(line.split()) for line in cleaned.splitlines()]
    cleaned = "\n".join(line for line in lines if line)
    return cleaned, findings


def check_canary(text: str, context: str) -> None:
    """Fail immediately if AGW-CANARY- appears in any output or outbound request."""
    if CANARY_PREFIX in text:
        raise CanaryTriggeredError(
            f"Canary string '{CANARY_PREFIX}' detected in {context}; aborting run."
        )


class EgressGuard:
    """Enforces the outbound HTTP host allowlist and canary check."""

    def __init__(self, rss_urls: list[str], allow_llm_hosts: bool = False) -> None:
        self.allowed_hosts: set[str] = set(BASE_ALLOWED_HOSTS)
        for url in rss_urls:
            host = (urlparse(url).hostname or "").lower()
            if host:
                self.allowed_hosts.add(host)
        if allow_llm_hosts:
            self.allowed_hosts.update(LLM_ALLOWED_HOSTS)

    def validate_url(self, url: str) -> str:
        """Validate scheme, host allowlist, and canary presence before any HTTP call."""
        check_canary(url, f"outbound URL {url}")
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in {"http", "https"} or host not in self.allowed_hosts:
            raise EgressBlockedError(
                f"Blocked outbound request to disallowed host '{host}' (url={url})"
            )
        return url
