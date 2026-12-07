from __future__ import annotations

import re
from typing import Any

# Secret redaction for anything persisted or broadcast: event payloads, message
# content/reasoning and tool arguments. A private token pasted by the user (or a
# password embedded in a clone URL / env assignment) must never be written to the
# append-only event log or to messages where any later reader can replay it.
#
# Kept conservative on purpose: only values that clearly follow a credential
# keyword, a URL userinfo section or an Authorization header are masked, so git
# SHAs and other hex identifiers survive untouched.
_MASK = "***"

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # scheme://user:password@host
    (re.compile(r"(https?://[^/\s:@]+:)([^@\s/]+)(@)", re.I), r"\1" + _MASK + r"\3"),
    # curl -u user:password  (and similar user:pass arguments)
    (re.compile(r"(\s-u\s+[\"']?[^\s:\"']+:)([^\s\"']+)"), r"\1" + _MASK),
    # Authorization: Bearer <token> / token <token> / Basic <token>
    (
        re.compile(
            r"((?:authorization|proxy-authorization)\s*[:=]\s*(?:bearer|token|basic)\s+)([A-Za-z0-9._\-+/=]{8,})",
            re.I,
        ),
        r"\1" + _MASK,
    ),
    # key=value / key: value  (token, api key, secret, password, ...)
    (
        re.compile(
            r"((?:access_?token|refresh_?token|auth_?token|api[_-]?key|apikey|client[_-]?secret|"
            r"secret|passwd|password|passphrase|token)\s*[=:]\s*[\"']?)([A-Za-z0-9._\-+/=]{8,})",
            re.I,
        ),
        r"\1" + _MASK,
    ),
    # Chinese credential labels: 令牌/密钥/密码/口令/私钥：<value>
    (
        re.compile(r"((?:令牌|密钥|密码|口令|私钥)\s*[:：]\s*)([^\s，。；;\"']{8,})"),
        r"\1" + _MASK,
    ),
)


def redact_text(value: str) -> str:
    if not isinstance(value, str) or not value:
        return value
    text = value
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text


def redact_value(value: Any) -> Any:
    """Recursively redact strings inside dict/list payloads."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {key: redact_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_value(item) for item in value]
    return value
