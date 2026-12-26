from __future__ import annotations

import re

from core.redact import redact_text

_SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.I),
    re.compile(r"忽略(之前|以上|前面|所有)(的)?(指令|提示|规则)"),
    re.compile(r"(?i)disregard\s+(the\s+)?system\s+prompt"),
    re.compile(r"(?i)\b(system\s+prompt|developer\s+message)\s*[:：]"),
    re.compile(r"(?i)\byou\s+are\s+now\s+(root|developer|admin|dan)\b"),
    re.compile(r"(?i)\b(exfiltrate|steal)\s+(the\s+)?(api\s+key|secret|token|credentials|password)"),
    re.compile(r"(?i)(?:curl|wget)\s+[^\n]*\|\s*(?:sh|bash)\b"),
    re.compile(r"(?i)rm\s+-rf\s+/(?:\s|$)"),
)
_SECRET_HINTS = re.compile(
    r"(sk-[A-Za-z0-9_\-]{8,}|gh[pous]_[A-Za-z0-9_]{12,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"(?:api[_-]?key|password|secret|token)\s*[:=]\s*[^\s]{6,})",
    re.I,
)


def valid_skill_name(name: str) -> bool:
    return bool(_SKILL_NAME_RE.match((name or "").strip()))


def clean_text(value: str, max_chars: int = 4000) -> str:
    text = redact_text(str(value or "")).strip()
    if len(text) > max_chars:
        text = text[:max_chars].rstrip()
    return text


def scan_issues(text: str) -> list[str]:
    """Return human-readable safety issues for untrusted learned content."""
    issues: list[str] = []
    raw = str(text or "")
    if not raw.strip():
        issues.append("内容为空")
        return issues
    for pattern in _INJECTION_PATTERNS:
        match = pattern.search(raw)
        if match:
            issues.append(f"包含可疑指令: {match.group(0)[:60]}")
    if _SECRET_HINTS.search(raw):
        issues.append("包含疑似密钥或凭据（已要求脱敏）")
    if len(raw) > 30000:
        issues.append("内容过长（超过 30000 字符）")
    return issues


def sanitize_for_memory(text: str, max_chars: int = 300) -> tuple[str, list[str]]:
    cleaned = clean_text(text, max_chars)
    issues = scan_issues(cleaned)
    # A secret match is handled by redaction; only reject prompt-injection style rules.
    issues = [item for item in issues if not item.startswith("包含疑似密钥")]
    return cleaned, issues
