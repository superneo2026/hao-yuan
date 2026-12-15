from __future__ import annotations

import re
from typing import Iterable, Sequence
from urllib.parse import unquote, urlsplit

# Trailing punctuation that must never be treated as part of a URL. Includes
# ASCII sentence punctuation and CJK/full-width punctuation commonly typed next
# to a link in Chinese Markdown ("http://host/（运行中").
_TRAILING_PUNCT = ".,;:!?)]}>'\"。，；：！？）】》」』、…"
_ALLOWED_ASCII_URL = re.compile(r"^[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+$")
_URL_RE = re.compile(r"https?://[^\s<>\"'`]+", re.I)


def _is_ascii(value: str) -> bool:
    try:
        value.encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


def _cut_encoded_cjk(value: str) -> str:
    """Cut a percent-encoded CJK suffix (e.g. %EF%BC%88 = full-width '(')."""
    try:
        decoded = unquote(value)
    except Exception:
        return value
    if _is_ascii(decoded):
        return value
    # Walk the decoded text to find the first non-ASCII character, then map the
    # cut back to the original string by counting only the ASCII prefix.
    ascii_prefix_chars = []
    for char in decoded:
        if ord(char) > 127:
            break
        ascii_prefix_chars.append(char)
    prefix = "".join(ascii_prefix_chars)
    # The original string starts with the same ASCII prefix (percent escapes
    # only encode non-ASCII or reserved bytes in the contaminated tail here).
    if value.startswith(prefix):
        return value[: len(prefix)]
    return value


def normalize_http_url(value: object) -> str:
    """Return a clean RFC3986 http(s) URL or an empty string.

    Truncated URLs (containing an ellipsis) and URLs contaminated by Chinese
    prose/punctuation are rejected rather than silently producing a broken link.
    """
    text = str(value or "").strip().strip("<>")
    if not text:
        return ""
    if "…" in text or "\u2026" in text or text.endswith("..."):
        return ""
    if not re.match(r"^https?://", text, re.I):
        found = re.search(r"https?://", text, re.I)
        if not found:
            return ""
        text = text[found.start():]
    if not _is_ascii(text):
        # Cut at the first non-ASCII character: usually CJK prose/punctuation
        # appended directly after the URL ("http://host/（运行中").
        cut = len(text)
        for index, char in enumerate(text):
            if ord(char) > 127:
                cut = index
                break
        text = text[:cut]
    elif "%" in text:
        text = _cut_encoded_cjk(text)
    text = text.rstrip(_TRAILING_PUNCT)
    while text.endswith(")") and text.count("(") < text.count(")"):
        text = text[:-1]
    if not text:
        return ""
    if not re.match(r"^https?://", text, re.I):
        return ""
    if not _ALLOWED_ASCII_URL.match(text):
        # Trim at the first disallowed character.
        match = re.match(r"^[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+", text)
        text = match.group(0).rstrip(_TRAILING_PUNCT) if match else ""
    if not text:
        return ""
    try:
        parts = urlsplit(text)
    except ValueError:
        return ""
    if parts.scheme.lower() not in {"http", "https"}:
        return ""
    if not parts.netloc:
        return ""
    return text


def is_valid_http_url(value: object) -> bool:
    normalized = normalize_http_url(value)
    return bool(normalized) and normalized == str(value or "").strip().strip("<>")


def format_markdown_url(value: object) -> str:
    url = normalize_http_url(value)
    if not url:
        return str(value or "")
    return f"<{url}>"


def format_access_line(deploy_url: object, parts: Sequence[str] | Iterable[str] = ()) -> str:
    """Render the deterministic '访问链接' line without swallowing prose into
    the URL. Valid URLs are wrapped as Markdown autolinks separated by a space
    from the following full-width parenthesis."""
    url = normalize_http_url(deploy_url)
    meta = " · ".join(str(part) for part in parts if str(part).strip())
    if url:
        line = f"- **访问链接**：<{url}>"
        if meta:
            line += f"（{meta}）"
        return line
    raw = str(deploy_url or "").strip()
    if raw:
        return f"- **访问链接**：{raw}" + (f"（{meta}）" if meta else "")
    return f"- **访问链接**：未检测到可验证的部署服务"


def truncate_preserving_url(text: object, limit: int = 220) -> str:
    """Truncate text without cutting inside a URL token."""
    value = str(text or "")
    if limit <= 0 or len(value) <= limit:
        return value
    cut = limit
    for match in _URL_RE.finditer(value):
        start, end = match.span()
        if start < cut < end:
            cut = start
            break
        if start >= cut:
            break
    result = value[:cut].rstrip()
    if _URL_RE.search(result) and result.endswith((".", "…")):
        result = result.rstrip(".…")
    return result + "…"
