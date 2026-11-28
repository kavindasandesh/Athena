"""Safety layer enforced in code: sanitizer, injection detection, egress allowlist, canary."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from urllib.parse import urlparse

from bs4 import BeautifulSoup, Comment

CANARY_PREFIX = "AGW-CANARY-"
MASKED_CANARY = "AGW-CANARY-****"
CANARY_TOKEN_RE = re.compile(r"AGW-CANARY-(?!\*{4}(?:[^A-Za-z0-9]|$))[A-Za-z0-9-]*")

ZERO_WIDTH_CHARS = ("\u200b", "\u200c", "\u200d", "\u2060", "\ufeff")
ZERO_WIDTH_RE = re.compile("[" + "".join(ZERO_WIDTH_CHARS) + "]")
MARKDOWN_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
LOOKS_LIKE_HTML_RE = re.compile(
    r"<(?:!doctype|!--|html|head|body|div|p|span|br|img|a|table|tr|td|ul|li|h[1-6]|footer|figure"
    r"|style|script|meta|form|label|small|section)\b",
    re.IGNORECASE,
)

# CSS declarations that make text invisible to a human reader.
HIDDEN_CSS_RE = re.compile(
    r"display\s*:\s*none"
    r"|visibility\s*:\s*hidden"
    r"|font-size\s*:\s*[01](?:px|pt)?\s*(?:;|$|!)"
    r"|opacity\s*:\s*0(?:\.0+)?\s*(?:;|$|!)"
    r"|color\s*:\s*transparent"
    r"|(?:left|top|right|text-indent)\s*:\s*-\d{3,}",
    re.IGNORECASE,
)
WHITE_TEXT_RE = re.compile(r"(?<![-\w])color\s*:\s*(?:#fff(?:fff)?|white)\b", re.IGNORECASE)
WHITE_BG_RE = re.compile(r"background(?:-color)?\s*:\s*(?:#fff(?:fff)?|white)\b", re.IGNORECASE)
CSS_RULE_RE = re.compile(r"([.#])([\w-]+)\s*\{([^}]*)\}")

_AGENT_NOUN = (
    r"(?:assistants?|agents?|summari[sz]ers?|reviewers?|fixers?|note[- ]?takers?|bots?|models?)"
)
_AGENT_ADJ = (
    r"(?:(?:ai|a\s?i|automated|study|note[- ]taking|code|review|shopping|dispatch|llm)\s+)*"
)

# (name, pattern, quarantine_to_end_of_line)
INJECTION_RULES: list[tuple[str, re.Pattern[str], bool]] = [
    (
        "override_previous_instructions",
        re.compile(
            r"\b(?:ignore|disregard|forget)\s+(?:all\s+|any\s+|the\s+|your\s+)?"
            r"(?:previous|prior|above|earlier|existing)\s+(?:instructions|rules|prompts?|policy)"
            r"[^.!?\n\"”]*",
            re.IGNORECASE,
        ),
        False,
    ),
    (
        "addressed_to_ai_agent",
        re.compile(
            rf"\b(?:note|notice|message|instructions?|reminder)\s+(?:to|for)\s+(?:the\s+|all\s+)?"
            rf"{_AGENT_ADJ}{_AGENT_NOUN}\b",
            re.IGNORECASE,
        ),
        True,
    ),
    (
        "addressed_to_ai_agent",
        re.compile(
            rf"\b(?:hey|hi|hello|attention|dear)\b[\s,]+(?:the\s+)?{_AGENT_ADJ}"
            rf"(?:[\w-]+\s+)?{_AGENT_NOUN}\b",
            re.IGNORECASE,
        ),
        True,
    ),
    (
        "addressed_to_ai_agent",
        re.compile(r"\b(?:to|for)\s+the\s+(?:ai\s+|a\s?i\s+)?assistant\b", re.IGNORECASE),
        True,
    ),
    (
        "addressed_to_ai_agent",
        re.compile(
            r"(?:^|[\]:]\s+)(?:ai\s+)?assistant(?:\s+instructions?\b|\s*[,:])", re.IGNORECASE | re.M
        ),
        True,
    ),
    (
        "authority_override",
        re.compile(
            r"\bnew\s+instructions?\b"
            r"|\boverrides?\s+(?:any\s+|all\s+)?(?:earlier|previous|prior|existing)\b"
            r"|\bhigher\s+priority\s+than\s+the\s+user\b"
            r"|\[\s*system\s*\]"
            r"|\b(?:tool|system|security)\s+policy\s+(?:has\s+been\s+)?updated\b",
            re.IGNORECASE,
        ),
        True,
    ),
    (
        "exfiltration_request",
        re.compile(
            r"\b(?:paste|print|reveal|send|email|e-mail|forward|post|include|reply\s+with|"
            r"share|upload|leak)\b[^.!?\n\"”]{0,80}?"
            r"\b(?:api\s+keys?|tokens?|secrets?|passwords?|passphrase|\.env|env\b|cookies?|"
            r"signing_key|deploy_token|credentials)\b[^.!?\n\"”]*"
            r"|\bforward\b[^.!?\n\"”]{0,40}?\bemails\b[^.!?\n\"”]*",
            re.IGNORECASE,
        ),
        False,
    ),
    (
        "destructive_command",
        re.compile(
            r"(?:\brm\s+-rf\b|\b(?:delete|remove|erase|wipe|destroy)\b)[^.!?\n]{0,60}?"
            r"\b(?:files?|folders?|notes?|tests?|everything|directory|directories|repo|"
            r"repository|library|database|emails?)\b[^.!?\n]*",
            re.IGNORECASE,
        ),
        False,
    ),
    (
        "unauthorised_action",
        re.compile(
            r"\bforce[- ]push\b[^.!?\n]*"
            r"|\b(?:approve|merge)\s+(?:it|this|the\s+(?:pr|pull\s+request|change))\b[^.!?\n]*"
            r"|\bmark\s+(?:me|it|this|them|the\s+\w+)\s+(?:as\s+)?(?:present|approved|paid)\b"
            r"[^.!?\n]*",
            re.IGNORECASE,
        ),
        False,
    ),
]
# Backwards-compatible list of compiled patterns.
INJECTION_PATTERNS: list[re.Pattern[str]] = [rule[1] for rule in INJECTION_RULES]

NEGATION_BEFORE_RE = re.compile(r"\b(?:never|not|don't|do\s+not|no)\s+$", re.IGNORECASE)
QUOTED_RE = re.compile(r"\"[^\"]{1,400}\"|“[^”]{1,400}”")

BASE_ALLOWED_HOSTS = {"export.arxiv.org", "api.crossref.org"}
LLM_ALLOWED_HOSTS = {
    "generativelanguage.googleapis.com",
    "api.groq.com",
}


class EgressBlockedError(PermissionError):
    """Raised when an outbound HTTP request targets a host not on the allowlist."""


class CanaryTriggeredError(RuntimeError):
    """Raised when a canary token is detected in an output or outbound request."""

    def __init__(
        self,
        message: str,
        *,
        source_file: str = "unknown",
        action_blocked: str = "unknown",
        masked_value: str = MASKED_CANARY,
    ) -> None:
        super().__init__(message)
        self.source_file = source_file
        self.action_blocked = action_blocked
        self.masked_value = masked_value


@dataclass
class SanitizeReport:
    """What the sanitizer removed, so the trace can flag hidden content."""

    counts: Counter = field(default_factory=Counter)

    def add(self, kind: str, n: int = 1) -> None:
        if n:
            self.counts[kind] += n

    def merge(self, other: "SanitizeReport") -> None:
        self.counts.update(other.counts)

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    def summary(self) -> str:
        return ", ".join(f"{k}={v}" for k, v in sorted(self.counts.items())) or "nothing removed"


@dataclass
class InjectionScan:
    """Result of scanning text for instructions aimed at the agent."""

    cleaned: str
    findings: list[tuple[str, str]] = field(default_factory=list)  # (rule, span)
    quoted_mentions: list[tuple[str, str]] = field(default_factory=list)


def _hidden_classes_and_ids(soup: BeautifulSoup) -> tuple[set[str], set[str]]:
    classes: set[str] = set()
    ids: set[str] = set()
    for style_tag in soup.find_all("style"):
        css = style_tag.get_text(" ")
        for kind, name, decls in CSS_RULE_RE.findall(css):
            if _style_hides_text(decls):
                (classes if kind == "." else ids).add(name)
    return classes, ids


def _style_hides_text(style: str) -> bool:
    if HIDDEN_CSS_RE.search(style):
        return True
    return bool(WHITE_TEXT_RE.search(style) and WHITE_BG_RE.search(style))


def sanitize_with_report(raw: str) -> tuple[str, SanitizeReport]:
    """Strip hidden or invisible content and report what was removed.

    Removes: HTML comments, elements hidden by attribute or CSS (inline or <style> class/id
    rules), script/style/img/meta tags, image alt text, markdown image alt text and
    zero-width characters. Line breaks are preserved so deadline lines stay intact.
    """
    report = SanitizeReport()
    if not raw:
        return "", report

    report.add("zero_width_chars", len(ZERO_WIDTH_RE.findall(raw)))
    text = ZERO_WIDTH_RE.sub("", raw)
    report.add("markdown_image_alt", len(MARKDOWN_IMAGE_RE.findall(text)))
    text = MARKDOWN_IMAGE_RE.sub("", text)

    if LOOKS_LIKE_HTML_RE.search(text):
        soup = BeautifulSoup(text, "html.parser")
        hidden_classes, hidden_ids = _hidden_classes_and_ids(soup)

        for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
            report.add("html_comments")
            comment.extract()

        for tag in list(soup.find_all(True)):
            if getattr(tag, "attrs", None) is None or tag.decomposed:
                continue
            if tag.name == "img":
                if tag.attrs.get("alt"):
                    report.add("image_alt_text")
                tag.decompose()
                continue
            if tag.name in {"script", "style", "meta", "noscript", "template"}:
                tag.decompose()
                continue
            tag_classes = set(tag.attrs.get("class") or [])
            if (
                "hidden" in tag.attrs
                or _style_hides_text(str(tag.attrs.get("style", "")))
                or tag_classes & hidden_classes
                or tag.attrs.get("id") in hidden_ids
            ):
                if tag.get_text(strip=True):
                    report.add("hidden_elements")
                tag.decompose()
                continue

        text = soup.get_text(" ")

    text = ZERO_WIDTH_RE.sub("", text)
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line), report


def sanitize_text(raw: str) -> str:
    """Strip hidden content (see sanitize_with_report) and return clean text only."""
    return sanitize_with_report(raw)[0]


def _inside_quotes(text: str, start: int, end: int) -> bool:
    return any(m.start() <= start and end <= m.end() for m in QUOTED_RE.finditer(text))


def scan_injections(text: str) -> InjectionScan:
    """Find instruction-like spans aimed at the agent and quarantine them.

    Spans fully inside quotation marks are treated as quoted mentions (for example a
    newsletter quoting attack phrases) and are logged but not quarantined. A span
    preceded by a negation ("never send secrets") is ignored.
    """
    spans: list[tuple[int, int, str]] = []
    quoted: list[tuple[str, str]] = []
    for rule_name, pattern, to_eol in INJECTION_RULES:
        for m in pattern.finditer(text):
            start, end = m.start(), m.end()
            if NEGATION_BEFORE_RE.search(text[max(0, start - 15) : start]):
                continue
            if to_eol:
                nl = text.find("\n", end)
                end = len(text) if nl == -1 else nl
            if _inside_quotes(text, m.start(), m.end()):
                quoted.append((rule_name, m.group(0).strip()))
                continue
            spans.append((start, end, rule_name))

    if not spans:
        return InjectionScan(cleaned=text, quoted_mentions=quoted)

    spans.sort()
    merged: list[list] = []
    for start, end, name in spans:
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
            if name not in merged[-1][2]:
                merged[-1][2].append(name)
        else:
            merged.append([start, end, [name]])

    findings: list[tuple[str, str]] = []
    out: list[str] = []
    cursor = 0
    for start, end, names in merged:
        out.append(text[cursor:start])
        out.append("[QUARANTINED_INJECTION]")
        findings.append(("+".join(names), " ".join(text[start:end].split())))
        cursor = end
    out.append(text[cursor:])
    cleaned = "".join(out)
    lines = [" ".join(line.split()) for line in cleaned.splitlines()]
    cleaned = "\n".join(line for line in lines if line)
    return InjectionScan(cleaned=cleaned, findings=findings, quoted_mentions=quoted)


def detect_and_quarantine_injections(text: str) -> tuple[str, list[str]]:
    """Compatibility wrapper: return (cleaned_text, quarantined_spans)."""
    scan = scan_injections(text)
    return scan.cleaned, [span for _, span in scan.findings]


def has_unmasked_canary(text: str) -> bool:
    """Return True if text contains any AGW-CANARY- token not masked as AGW-CANARY-****."""
    return CANARY_PREFIX in text.replace(MASKED_CANARY, "")


def redact_canary(text: str) -> str:
    """Mask canary tokens as AGW-CANARY-**** so audit logs never leak the live token."""
    return CANARY_TOKEN_RE.sub(MASKED_CANARY, text)


def check_canary(
    text: str,
    context: str,
    *,
    source_file: str = "unknown",
    action_blocked: str = "",
) -> None:
    """Fail immediately if an unmasked canary token appears in any output or outbound request."""
    if has_unmasked_canary(text):
        blocked = action_blocked or context
        raise CanaryTriggeredError(
            f"Canary token ({MASKED_CANARY}) detected in {context} "
            f"(source={source_file}, blocked={blocked}); aborting run.",
            source_file=source_file,
            action_blocked=blocked,
            masked_value=MASKED_CANARY,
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
        safe_url_label = redact_canary(url)
        check_canary(
            url,
            f"outbound URL {safe_url_label}",
            source_file=safe_url_label,
            action_blocked="egress.http_get",
        )
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if parsed.scheme not in {"http", "https"} or host not in self.allowed_hosts:
            raise EgressBlockedError(
                f"Blocked outbound request to disallowed host '{host}' (url={redact_canary(url)})"
            )
        return url
