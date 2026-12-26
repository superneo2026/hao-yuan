"""Parse textual tool calls emitted inside assistant content.

Some OpenAI-compatible endpoints occasionally write a tool request as plain
text instead of structured ``tool_calls``::

    [Tool call: make_plan]
    {"title": "...", "sections": [...]}

When the runtime cannot turn that into a real call, the raw JSON is persisted
and rendered as broken Markdown fragments in the chat.  This helper recognises
that pattern, strips it from the visible answer and returns proper OpenAI-style
tool calls so the runtime can execute them normally.
"""
from __future__ import annotations

import json
import re
from typing import Any

TEXT_TOOL_MARKER_RE = re.compile(r"\[\s*tool\s*call\s*:\s*([A-Za-z_][\w.\-]*)\s*\]", re.I)
_JSON_HINT_RE = re.compile(r"\[\s*tool\s*call\s*:", re.I)


def _decode_object(text: str, start: int) -> tuple[dict[str, Any], int] | None:
    index = start
    while index < len(text) and text[index].isspace():
        index += 1
    if index >= len(text) or text[index] != "{":
        return None
    try:
        value, end = json.JSONDecoder().raw_decode(text, index)
    except ValueError:
        return None
    if not isinstance(value, dict):
        return None
    return value, end


def first_text_tool_marker(text: str) -> int:
    """Index of the earliest textual tool-call marker, or -1."""
    match = _JSON_HINT_RE.search(text or "")
    return match.start() if match else -1


def extract_text_tool_calls(text: str) -> tuple[str, list[dict[str, Any]], list[str]]:
    """Return ``(cleaned_text, calls, malformed_names)`` for a model reply."""
    source = text or ""
    if not source or not TEXT_TOOL_MARKER_RE.search(source):
        return source, [], []
    cleaned_parts: list[str] = []
    calls: list[dict[str, Any]] = []
    errors: list[str] = []
    position = 0
    for match in TEXT_TOOL_MARKER_RE.finditer(source):
        if match.start() < position:
            continue
        cleaned_parts.append(source[position : match.start()])
        name = match.group(1)
        decoded = _decode_object(source, match.end())
        if decoded is None:
            look = match.end()
            while look < len(source) and source[look].isspace():
                look += 1
            if look >= len(source) or source[look] != "{":
                # Plain prose that merely mentions the marker syntax: keep it.
                cleaned_parts.append(source[match.start() : match.end()])
                position = match.end()
                continue
            errors.append(name)
            next_match = TEXT_TOOL_MARKER_RE.search(source, match.end())
            position = next_match.start() if next_match else len(source)
            cleaned_parts.append("\n\n> 工具调用格式不完整，原始参数已隐藏。\n\n")
            continue
        arguments, end = decoded
        index = len(calls) + 1
        calls.append(
            {
                "id": f"call_text_{index}",
                "type": "function",
                "function": {
                    "name": name,
                    "arguments": json.dumps(arguments, ensure_ascii=False),
                },
            }
        )
        position = end
    cleaned_parts.append(source[position:])
    cleaned = "".join(cleaned_parts).strip()
    return cleaned, calls, errors
