"""Server-side privacy boundary — second layer behind the extension.

Mirrors ``extension/redact.js``. The extension redacts before anything leaves
the browser; this module re-applies the same rules at ingest so that events
from older extension builds, hand-edited export files, or other clients are
never persisted unredacted.

Both implementations are checked against the shared vectors in
``extension/tests/redaction-vectors.json``. Change them together.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote, unquote

__all__ = ["redact_text", "redact_url", "redact_event", "redact_events", "is_sensitive_name"]

# ---------------------------------------------------------------------------
# Free text
# ---------------------------------------------------------------------------


def _luhn_valid(s: str) -> bool:
    digits = re.sub(r"\D", "", s)
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = ord(ch) - 48
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


_TEXT_PATTERNS: list[tuple[re.Pattern, Any]] = [
    (re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\b", re.A), "[JWT]"),
    (re.compile(r"\b(Bearer|Basic|Token)\s+[A-Za-z0-9._~+/=-]{8,}", re.I | re.A), r"\1 [REDACTED]"),
    (re.compile(r"\b(?:sk|pk|rk)_(?:live|test)_[A-Za-z0-9]{8,}\b", re.A), "[SECRET]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b", re.A), "[SECRET]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b", re.A), "[SECRET]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", re.A), "[EMAIL]"),
    (re.compile(r"\b\d(?:[ -]?\d){12,18}\b", re.A), lambda m: "[CARD]" if _luhn_valid(m.group(0)) else m.group(0)),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b", re.A), "[SSN]"),
    (re.compile(r"(?:\+\d{1,3}[\s.-]?)?\(?\b\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b", re.A), "[PHONE]"),
]


def redact_text(value: Any) -> Any:
    if not isinstance(value, str) or not value:
        return value
    out = value
    for pattern, repl in _TEXT_PATTERNS:
        out = pattern.sub(repl, out)
    return out


# ---------------------------------------------------------------------------
# URLs
# ---------------------------------------------------------------------------

_SENSITIVE_WORDS = {
    "token", "auth", "authorization", "key", "apikey", "secret", "password",
    "passwd", "pwd", "pass", "passcode", "pin", "session", "sessionid", "sid",
    "code", "otp", "mfa", "email", "mail", "phone", "tel", "mobile", "ssn",
    "card", "cc", "cvv", "cvc", "iban", "signature", "sig", "jwt",
    "credential", "credentials", "nonce", "cookie", "dob", "birthdate",
}

_OPAQUE_SEGMENT_RE = re.compile(r"^(?=.*\d)(?=.*[A-Za-z])[A-Za-z0-9_\-.~]{24,}$")


def _split_words(name: str) -> list[str]:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(name)).lower()
    return [w for w in re.split(r"[^a-z0-9]+", s) if w]


def is_sensitive_name(name: str) -> bool:
    if not name:
        return False
    if re.sub(r"[^a-z0-9]", "", str(name).lower()) in _SENSITIVE_WORDS:
        return True
    return any(w in _SENSITIVE_WORDS for w in _split_words(name))


def _decode(s: str) -> str:
    try:
        return unquote(s, errors="strict")
    except Exception:
        return s


def _encode_if_changed(raw: str, redacted_decoded: str) -> str:
    if _decode(raw.replace("+", " ")) == redacted_decoded:
        return raw
    return quote(redacted_decoded, safe="[]!*'()")  # match encodeURIComponent


def _redact_params(query: str) -> str:
    parts = []
    for pair in query.split("&"):
        if not pair:
            parts.append(pair)
            continue
        if "=" not in pair:
            parts.append(_encode_if_changed(pair, redact_text(_decode(pair))))
            continue
        raw_key, raw_val = pair.split("=", 1)
        key = _decode(raw_key.replace("+", " "))
        if is_sensitive_name(key):
            parts.append(f"{raw_key}=[REDACTED]")
            continue
        val = _decode(raw_val.replace("+", " "))
        parts.append(f"{raw_key}={_encode_if_changed(raw_val, redact_text(val))}")
    return "&".join(parts)


def _redact_path(path: str) -> str:
    segs = []
    for seg in path.split("/"):
        if not seg:
            segs.append(seg)
            continue
        decoded = _decode(seg)
        if re.fullmatch(r"[0-9]+", decoded):
            looks_like_card = 13 <= len(decoded) <= 19 and _luhn_valid(decoded)
            segs.append("[CARD]" if looks_like_card else seg)
        elif _OPAQUE_SEGMENT_RE.match(decoded) and max(len(c) for c in decoded.split("-")) >= 20:
            # long + mixed letters/digits, but not a hyphenated slug or UUID
            segs.append("[TOKEN]")
        else:
            segs.append(_encode_if_changed(seg, redact_text(decoded)))
    return "/".join(segs)


_SCHEME_RE = re.compile(r"^([a-z][a-z0-9+.-]*):", re.I)
_AUTHORITY_RE = re.compile(r"^([a-z][a-z0-9+.-]*:)?//([^/?#]*)", re.I)


def redact_url(value: Any) -> Any:
    if not isinstance(value, str) or not value:
        return value
    s = value.strip()

    m = _SCHEME_RE.match(s)
    if m and not re.fullmatch(r"https?|wss?|file", m.group(1), re.I):
        if m.group(1).lower() == "data":
            return "data:[REDACTED]"
        return redact_text(s)

    rest, prefix = s, ""
    a = _AUTHORITY_RE.match(rest)
    if a:
        authority = a.group(2)
        if "@" in authority:
            authority = "[REDACTED]@" + authority.rsplit("@", 1)[1]
        prefix = (a.group(1) or "") + "//" + authority
        rest = rest[a.end():]

    has_hash = "#" in rest
    hash_part = ""
    if has_hash:
        rest, hash_part = rest.split("#", 1)
    query = None
    if "?" in rest:
        rest, query = rest.split("?", 1)

    out = prefix + _redact_path(rest)
    if query is not None:
        out += "?" + _redact_params(query)
    if has_hash:
        if "=" in hash_part:
            hq = hash_part.find("?")
            if hq != -1 and "=" not in hash_part[:hq]:
                out += "#" + _redact_path(hash_part[:hq]) + "?" + _redact_params(hash_part[hq + 1:])
            else:
                out += "#" + _redact_params(hash_part)
        else:
            out += "#" + _redact_path(hash_part)
    return out


# ---------------------------------------------------------------------------
# Whole events
# ---------------------------------------------------------------------------

_URL_KEYS = {
    "url", "toUrl", "fromUrl", "href", "src", "referrer", "action", "currentSrc",
    "to_url", "from_url",
}
_SKIP_KEYS = {
    "type", "trigger", "navigationType", "tagName", "inputType", "testIdAttr",
    "key", "code", "combo", "role", "readyState", "lang",
}
_TOP_LEVEL_SKIP_KEYS = {"id", "sessionId", "session_id", "tabId", "isoTime", "timestamp", "domain"}


def redact_event(value: Any, key: str | None = None, depth: int = 0) -> Any:
    """Return a redacted deep copy of an event (dict) or any nested value."""
    if isinstance(value, str):
        if key in _SKIP_KEYS:
            return value
        if depth == 1 and key in _TOP_LEVEL_SKIP_KEYS:
            return value
        if key in _URL_KEYS:
            return redact_url(value)
        return redact_text(value)
    if isinstance(value, list):
        return [redact_event(v, key, depth) for v in value]
    if isinstance(value, dict):
        return {k: redact_event(v, k, depth + 1) for k, v in value.items()}
    return value


def redact_events(events: list) -> list:
    return [redact_event(e) for e in events]
