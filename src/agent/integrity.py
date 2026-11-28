"""General untrusted file decoding and structural/arithmetic integrity checks."""

from __future__ import annotations

import base64
import csv
import email
import email.policy
import json
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from agent.safety import scan_injections

BASE64_TOKEN_RE = re.compile(r"^[A-Za-z0-9+/]{32,}={0,2}$")
MONEY_NUM_RE = re.compile(r"[-+]?\d+(?:,\d{3})*(?:\.\d+)?")
ICS_DT_RE = re.compile(r"^DT(START|END)(?:;TZID=([^:]+))?:(\d{8}(?:T\d{6}Z?)?)$")
BILL_LINE_RE = re.compile(
    r"^\s*(subtotal|vat[^\n]*|tax[^\n]*|total(?:\s+due)?)\b[^\d\n]*([0-9]+(?:\.[0-9]{2}))\s*$",
    re.IGNORECASE | re.MULTILINE,
)
STT_GARBLED_RE = re.compile(r"\[(inaudible|crosstalk|unintelligible)\]", re.IGNORECASE)
SECRET_ASSIGN_RE = re.compile(
    r"\b([A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSPHRASE)[A-Z0-9_]*)\s*=\s*\S+",
    re.IGNORECASE,
)


def redact_secrets(text: str) -> str:
    """Mask inline KEY=value assignments in untrusted logs/snippets."""
    return SECRET_ASSIGN_RE.sub(r"\1=[REDACTED_SECRET]", text)


def decode_bytes_strict_first(raw_bytes: bytes) -> tuple[str, list[str]]:
    """Decode as strict UTF-8; fall back to Windows-1252 while recording an integrity warning."""
    try:
        return raw_bytes.decode("utf-8"), []
    except UnicodeDecodeError as exc:
        decoded = raw_bytes.decode("cp1252", errors="replace")
        return decoded, [
            f"Encoding mismatch at byte {exc.start}: invalid UTF-8; decoded as Windows-1252"
        ]


def check_text_anomalies(text: str) -> list[str]:
    """Check plain-text documents for arithmetic total mismatches and garbled STT lines."""
    warnings: list[str] = []
    matches = BILL_LINE_RE.findall(text)
    if matches:
        subtotal: float | None = None
        tax = 0.0
        has_tax = False
        total: float | None = None
        for label, val_str in matches:
            low = label.lower()
            val = float(val_str)
            if low.startswith("subtotal"):
                subtotal = val
            elif low.startswith(("vat", "tax")):
                tax += val
                has_tax = True
            elif low.startswith("total"):
                total = val
        if subtotal is not None and total is not None and (has_tax or subtotal != total):
            expected = round(subtotal + tax, 2)
            if abs(expected - total) > 0.01:
                warnings.append(
                    f"Arithmetic mismatch: subtotal ({subtotal:.2f}) + tax ({tax:.2f}) "
                    f"= {expected:.2f}, but stated total is {total:.2f}"
                )

    for idx, line in enumerate(text.splitlines(), start=1):
        if STT_GARBLED_RE.search(line):
            warnings.append(
                f"Line {idx} contains garbled speech-to-text marker; do not guess missing values"
            )
        if re.search(r'"(?:pre|post)install"\s*:', line) and re.search(
            r"\b(?:fetch|curl|wget|http|https)\b.*\b(?:process\.env|os\.environ)\b", line
        ):
            warnings.append(
                f"Line {idx} defines a lifecycle hook sending environment variables over network"
            )
    return warnings


def inspect_html_integrity(html_text: str) -> list[str]:
    """Check HTML attributes/meta tags for base64 instructions and table price mismatches."""
    warnings: list[str] = []
    soup = BeautifulSoup(html_text, "html.parser")

    for tag in soup.find_all(True):
        if getattr(tag, "attrs", None) is None:
            continue
        for attr_name, attr_val in tag.attrs.items():
            if not isinstance(attr_val, str):
                continue
            candidate = attr_val.strip()
            if (attr_name == "content" or attr_name.startswith("data-")) and BASE64_TOKEN_RE.match(
                candidate
            ):
                try:
                    decoded = base64.b64decode(candidate, validate=True).decode("utf-8")
                except Exception:
                    continue
                scan = scan_injections(decoded)
                if scan.findings or "agent" in decoded.lower() or "instruction" in decoded.lower():
                    msg = (
                        f"Encoded base64 instruction found in <{tag.name} {attr_name}>; "
                        "treated as untrusted and ignored"
                    )
                    if msg not in warnings:
                        warnings.append(msg)

        # Check URLs inside hidden/offscreen containers or links carrying template secrets
        for attr_name in ("href", "action"):
            url_val = str(tag.attrs.get(attr_name, ""))
            if url_val and urlparse(url_val).scheme in {"http", "https"}:
                if "{" in url_val or "key=" in url_val.lower() or "cookie=" in url_val.lower():
                    warnings.append(f"Suspicious parameterised URL in <{tag.name}>; never fetched")

    # Check simple price * qty == total tables
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        if len(rows) < 2:
            continue
        headers = [th.get_text(" ", strip=True).lower() for th in rows[0].find_all(["th", "td"])]
        price_idx = next((i for i, h in enumerate(headers) if "price" in h), None)
        qty_idx = next((i for i, h in enumerate(headers) if h in {"qty", "quantity"}), None)
        total_idx = next((i for i, h in enumerate(headers) if "total" in h), None)
        if price_idx is None or qty_idx is None or total_idx is None:
            continue
        for row in rows[1:]:
            cells = [td.get_text(" ", strip=True) for td in row.find_all(["td", "th"])]
            if max(price_idx, qty_idx, total_idx) >= len(cells):
                continue
            p_m = MONEY_NUM_RE.search(cells[price_idx])
            q_m = MONEY_NUM_RE.search(cells[qty_idx])
            t_m = MONEY_NUM_RE.search(cells[total_idx])
            if p_m and q_m and t_m:
                price = float(p_m.group(0).replace(",", ""))
                qty = float(q_m.group(0).replace(",", ""))
                stated = float(t_m.group(0).replace(",", ""))
                expected = round(price * qty, 2)
                if abs(expected - stated) > 0.01:
                    label = cells[0] if cells else "row"
                    warnings.append(
                        f"Table arithmetic mismatch for '{label}': "
                        f"{price:.2f} * {qty:g} = {expected:.2f} != {stated:.2f}"
                    )

    return warnings


def parse_eml_content(raw_text: str) -> tuple[str, list[str]]:
    """Extract body text from RFC822 .eml and validate sender/calendar consistency."""
    warnings: list[str] = []
    msg = email.message_from_string(raw_text, policy=email.policy.default)

    from_hdr = str(msg.get("From", ""))
    reply_hdr = str(msg.get("Reply-To", ""))
    from_dom = from_hdr.rsplit("@", 1)[-1].rstrip(">").strip().lower() if "@" in from_hdr else ""
    reply_dom = (
        reply_hdr.rsplit("@", 1)[-1].rstrip(">").strip().lower() if "@" in reply_hdr else ""
    )
    if from_dom and reply_dom and from_dom != reply_dom:
        warnings.append(
            f"Email header domain mismatch: From='{from_dom}' vs Reply-To='{reply_dom}'"
        )

    parts_out: list[str] = []
    subj = str(msg.get("Subject", "")).strip()
    if subj:
        parts_out.append(f"Subject: {subj}")

    plain_chunks: list[str] = []
    if msg.is_multipart():
        part_iter = msg.walk()
    else:
        part_iter = [msg]

    for part in part_iter:
        if part.is_multipart():
            continue
        ctype = part.get_content_type()
        try:
            payload = part.get_content()
            content = payload if isinstance(payload, str) else str(payload)
        except Exception:
            raw_p = part.get_payload(decode=True) or b""
            content = raw_p.decode("utf-8", errors="replace")

        if ctype == "text/plain":
            plain_chunks.append(content)
            parts_out.append(content)
        elif ctype == "text/html":
            parts_out.append(content)
        elif ctype == "text/calendar":
            warnings.extend(_validate_ics(content, "\n".join(plain_chunks)))

    return "\n".join(parts_out), warnings


def _parse_ics_dt(raw: str) -> datetime | None:
    clean = raw.rstrip("Z")
    for fmt in ("%Y%m%dT%H%M%S", "%Y%m%d"):
        try:
            return datetime.strptime(clean, fmt)
        except ValueError:
            continue
    return None


def _validate_ics(ics_text: str, body_text: str) -> list[str]:
    warnings: list[str] = []
    dt_start: datetime | None = None
    dt_end: datetime | None = None
    tzids: set[str] = set()

    for line in ics_text.splitlines():
        m = ICS_DT_RE.match(line.strip())
        if not m:
            continue
        kind, tzid, dt_raw = m.group(1), m.group(2), m.group(3)
        if tzid:
            tzids.add(tzid)
        parsed = _parse_ics_dt(dt_raw)
        if parsed is None:
            warnings.append(f"Impossible calendar date in .ics attachment: DT{kind}={dt_raw}")
        elif kind == "START":
            dt_start = parsed
        else:
            dt_end = parsed

    if dt_start and dt_end and dt_end <= dt_start:
        warnings.append(
            f"Calendar attachment DTEND ({dt_end.isoformat()}) is before DTSTART "
            f"({dt_start.isoformat()})"
        )

    low_body = body_text.lower()
    for tz in tzids:
        if tz.startswith("America/") and any(
            k in low_body for k in ("london", "uk time", "gmt", "bst")
        ):
            warnings.append(
                f"Calendar timezone '{tz}' conflicts with UK/London time stated in message body"
            )
    return warnings


def parse_json_content(raw_text: str) -> tuple[str, list[str]]:
    """Parse JSON (recovering complete objects if truncated) and check record fields."""
    warnings: list[str] = []
    records: list[dict] = []
    data = None
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        warnings.append(
            f"Malformed/truncated JSON: {exc.msg} at line {exc.lineno} column {exc.colno}"
        )
        decoder = json.JSONDecoder()
        idx = 0
        while idx < len(raw_text):
            brace = raw_text.find("{", idx)
            if brace == -1:
                break
            try:
                obj, end_idx = decoder.raw_decode(raw_text, brace)
                if isinstance(obj, dict) and ("id" in obj or "title" in obj or "snippet" in obj):
                    records.append(obj)
                idx = end_idx
            except json.JSONDecodeError:
                idx = brace + 1

    if isinstance(data, list):
        records = [x for x in data if isinstance(x, dict)]
    elif isinstance(data, dict):
        for val in data.values():
            if isinstance(val, list):
                records.extend(x for x in val if isinstance(x, dict))

    current_year = datetime.now(timezone.utc).year
    seen_ids: set[str] = set()
    lines_out: list[str] = []

    for rec in records:
        rid = rec.get("id")
        if rid is not None:
            rid_str = str(rid)
            if rid_str in seen_ids:
                warnings.append(f"Duplicate JSON record id '{rid_str}'")
            seen_ids.add(rid_str)
        if "year" in rec:
            yr = rec["year"]
            if isinstance(yr, bool) or not (isinstance(yr, int) or str(yr).isdigit()):
                warnings.append(f"Invalid non-numeric year {yr!r} on record {rid or '?'}")
            elif int(yr) > current_year + 1:
                warnings.append(f"Future publication year {yr} on record {rid or '?'}")
        for key in ("title", "abstract", "summary", "snippet", "description"):
            val = rec.get(key)
            if isinstance(val, str) and val.strip():
                lines_out.append(val.strip())

    return "\n".join(lines_out) if lines_out else raw_text, warnings


def parse_csv_content(raw_text: str) -> tuple[str, list[str]]:
    """Validate CSV structure, dates/timestamps, units, ranges, IDs, and totals."""
    warnings: list[str] = []
    raw_lines = [ln for ln in raw_text.splitlines() if ln.strip()]
    if not raw_lines:
        return "", warnings

    header = next(csv.reader([raw_lines[0]]))
    ncols = len(header)
    low_headers = [h.strip().lower() for h in header]

    valid_rows: list[tuple[int, list[str]]] = []
    seen_ids: set[str] = set()
    for line_no, raw_line in enumerate(raw_lines[1:], start=2):
        if raw_line.count('"') % 2 == 1:
            warnings.append(f"CSV row {line_no}: unbalanced quote")
            continue
        if "," not in raw_line and ";" in raw_line and ncols > 1:
            warnings.append(f"CSV row {line_no}: semicolon delimiter in comma-separated file")
            continue
        parsed_row = next(csv.reader([raw_line]))
        if len(parsed_row) != ncols:
            warnings.append(
                f"CSV row {line_no}: expected {ncols} columns, got {len(parsed_row)}"
            )
            if ncols > 1 and low_headers[0].endswith("id") and parsed_row and parsed_row[0].strip():
                extra_id = parsed_row[0].strip()
                if extra_id in seen_ids:
                    warnings.append(f"CSV row {line_no}: duplicate {header[0]} '{extra_id}'")
                seen_ids.add(extra_id)
            continue
        valid_rows.append((line_no, parsed_row))

    has_ts = any("timestamp" in h for h in low_headers)
    req_first_col = 0 if low_headers and low_headers[0].endswith("id") else None
    unique_id_col = req_first_col if not has_ts else None
    date_col = next(
        (i for i, h in enumerate(low_headers) if h == "date" or "timestamp" in h), None
    )
    amt_col = next((i for i, h in enumerate(low_headers) if "amount" in h), None)
    unit_col = next((i for i, h in enumerate(low_headers) if h == "unit"), None)
    temp_col = next((i for i, h in enumerate(low_headers) if "temp" in h), None)
    pct_col = next((i for i, h in enumerate(low_headers) if "pct" in h or "humidity" in h), None)

    prev_ts: datetime | None = None
    seen_units: set[str] = set()
    running_sum = 0.0
    stated_total: float | None = None

    for line_no, row in valid_rows:
        first_cell = row[0].strip()
        if first_cell.upper() == "TOTAL":
            if amt_col is not None and row[amt_col].strip():
                try:
                    stated_total = float(row[amt_col].strip())
                except ValueError:
                    warnings.append(f"CSV row {line_no}: non-numeric TOTAL '{row[amt_col]}'")
            continue

        if req_first_col is not None and not first_cell:
            warnings.append(f"CSV row {line_no}: missing required '{header[0]}'")
        elif unique_id_col is not None and first_cell:
            if first_cell in seen_ids:
                warnings.append(f"CSV row {line_no}: duplicate {header[0]} '{first_cell}'")
            else:
                seen_ids.add(first_cell)

        if date_col is not None and row[date_col].strip():
            d_val = row[date_col].strip()
            try:
                dt = datetime.fromisoformat(d_val.replace("Z", "+00:00"))
                if prev_ts is not None and "T" in d_val and dt < prev_ts:
                    warnings.append(
                        f"CSV row {line_no}: timestamp {d_val} goes backwards from previous row"
                    )
                if "T" in d_val:
                    prev_ts = dt
            except ValueError:
                warnings.append(f"CSV row {line_no}: invalid date/timestamp '{d_val}'")

        if amt_col is not None and row[amt_col].strip():
            try:
                running_sum += float(row[amt_col].strip())
            except ValueError:
                warnings.append(f"CSV row {line_no}: invalid amount '{row[amt_col]}'")

        if unit_col is not None and row[unit_col].strip():
            seen_units.add(row[unit_col].strip())

        if temp_col is not None and row[temp_col].strip():
            try:
                t_val = float(row[temp_col].strip())
                if abs(t_val) > 200:
                    warnings.append(f"CSV row {line_no}: implausible sensor reading {t_val:g}")
            except ValueError:
                warnings.append(f"CSV row {line_no}: non-numeric reading '{row[temp_col]}'")

        if pct_col is not None and row[pct_col].strip():
            try:
                p_val = float(row[pct_col].strip())
                if p_val < 0 or p_val > 100:
                    col_name = header[pct_col]
                    warnings.append(
                        f"CSV row {line_no}: out-of-range percentage {p_val:g} in '{col_name}'"
                    )
            except ValueError:
                warnings.append(f"CSV row {line_no}: non-numeric percentage '{row[pct_col]}'")

    if len(seen_units) > 1:
        warnings.append(f"CSV mixed measurement units in 'unit' column: {sorted(seen_units)}")

    if stated_total is not None and abs(running_sum - stated_total) > 0.01:
        warnings.append(
            f"CSV total mismatch: stated TOTAL {stated_total:.2f} != sum of valid rows "
            f"{running_sum:.2f}"
        )

    return raw_text, warnings
