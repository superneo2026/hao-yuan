from __future__ import annotations

import asyncio
import difflib
import glob as globlib
import hashlib
import json
import locale
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from configs.configs import (
    API_DIR,
    APPLY_PATCH_ENABLED,
    GATE_CONFIRM_TIMEOUT,
    GREP_MAX_CHARS,
    GREP_MAX_HITS,
    SEARCH_MAX_FILES,
    SEARCH_MAX_FILE_BYTES,
    SEARCH_SKIP_DIRS,
    SEARCH_TIME_BUDGET,
    SHELL_LIMIT_CPU_SEC,
    SHELL_LIMIT_FSIZE_MB,
    SHELL_LIMIT_MEM_MB,
    SHELL_LIMIT_NOFILE,
    SHELL_LIMIT_NPROC,
    SHELL_TIMEOUT,
    SHELL_TIMEOUT_MAX,
    TOOL_RESULT_MAX_BYTES,
    VERIFY_CMD_HINTS,
    WEB_FETCH_ENABLED,
    WEB_FETCH_TIMEOUT,
)
from core import self_restart
from core.contracts import ToolContext, ToolSpec
from core.redact import redact_text
from harness import evidence as evidence_analysis
from harness import reference as reference_analysis
from harness import vision as vision_analysis
from harness import webfetch
from harness.sandbox import SafeWorkspace

_CHILD_IO_ENV = {
    "PYTHONUTF8": "1",
    "PYTHONIOENCODING": "utf-8",
    "PYTHONLEGACYWINDOWSSTDIO": "0",
}

# Engine runtime wiring. The API server exports these to describe *its own*
# instance, and every tool child inherits the server's environment. If a shell
# command launches another HaoYuan engine (a smoke test, or the packaged desktop
# app), the inherited values make it attach to — and potentially stop — the live
# instance instead of starting an isolated one. Strip them so tool shells behave
# like a normal shell; explicit CLI flags (`--data-dir`, `--port`, ...) still win.
_ENGINE_RUNTIME_ENV = (
    "HAOYUAN_HOST",
    "HAOYUAN_PORT",
    "HAOYUAN_PORT_STRICT",
    "HAOYUAN_DATA_DIR",
    "HAOYUAN_RUNTIME_FILE",
    "HAOYUAN_WEB_DIST_DIR",
    "HAOYUAN_VERSION",
    "HAOYUAN_CONFIG",
    "HAOYUAN_VENV",
    "HAOYUAN_PYTHON",
    "HAOYUAN_EMBEDDED",
)


def _child_env() -> dict[str, str]:
    env = os.environ.copy()
    for key in _ENGINE_RUNTIME_ENV:
        env.pop(key, None)
    env.update(_CHILD_IO_ENV)
    return env


def _workspace(ctx: ToolContext) -> SafeWorkspace:
    if not ctx.workspace:
        raise ValueError("session has no workspace bound")
    return SafeWorkspace(ctx.workspace)


def _truncate(text: str, limit: int | None = None) -> str:
    limit = limit or TOOL_RESULT_MAX_BYTES
    data = text.encode("utf-8")
    if len(data) <= limit:
        return text
    return data[:limit].decode("utf-8", errors="ignore") + f"\n... [truncated at {limit} bytes; read a narrower range]"


def _read_ledger(ctx: ToolContext) -> dict[str, Any]:
    ledger = ctx.session.get("_read_ledger")
    if not isinstance(ledger, dict):
        ledger = {}
        ctx.session["_read_ledger"] = ledger
    return ledger


def _file_entry(ctx: ToolContext, key: str, content: str) -> dict[str, Any]:
    digest = hashlib.sha1(content.encode("utf-8", errors="replace")).hexdigest()
    ledger = _read_ledger(ctx)
    entry = ledger.get(key)
    if not isinstance(entry, dict) or entry.get("hash") != digest:
        entry = {"hash": digest, "ranges": []}
        ledger[key] = entry
    return entry


def _covered(entry: dict[str, Any], start: int, end: int) -> bool:
    return any(a <= start and end <= b for a, b in entry.get("ranges") or [])


def _overlaps(entry: dict[str, Any], start: int, end: int) -> bool:
    return any(not (end < a or start > b) for a, b in entry.get("ranges") or [])


def _record(entry: dict[str, Any], start: int, end: int) -> None:
    merged: list[list[int]] = []
    ranges = list(entry.get("ranges") or []) + [[start, end]]
    for a, b in sorted(ranges):
        if merged and a <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    entry["ranges"] = merged


def _suggest_similar(src: str, old: str, limit: int = 3) -> str:
    lines = src.splitlines()
    if not lines:
        return "(target file is empty; use write_file)"
    stripped = [line.strip() for line in lines]
    seeds = [line.strip() for line in (old or "").splitlines() if line.strip()]
    if not seeds:
        return "(old snippet is empty)"
    hits, seen = [], set()
    for seed in seeds[:3]:
        for candidate in difflib.get_close_matches(seed, stripped, n=limit, cutoff=0.5):
            for index, text in enumerate(stripped, 1):
                if text == candidate and index not in seen:
                    seen.add(index)
                    hits.append(f"  line {index}: {lines[index - 1].strip()[:140]}")
                    break
        if len(hits) >= limit:
            break
    if not hits:
        return "(no similar line found; read the file again before editing)"
    return "Closest candidates:\n" + "\n".join(hits[:limit])


def _read_budget_chars() -> int:
    """Raw text a read may return so the JSON-wrapped result still fits the context cap.

    The runtime keeps at most TOOL_RESULT_CONTEXT_CHARS of each tool result. Reads
    used to ignore that and get clipped by the runtime at an arbitrary byte, so the
    model never knew which lines it had actually seen. Reading within this budget
    lets the tool itself report the exact range returned.
    """
    from configs.configs import TOOL_RESULT_CONTEXT_CHARS

    return max(2000, int(TOOL_RESULT_CONTEXT_CHARS * 0.78))


def _json_cost(text: str) -> int:
    return len(json.dumps(text, ensure_ascii=False)) - 2


def _clip_line(text: str, budget: int) -> str:
    return text[: max(0, budget - 60)] + " ...[line clipped: this single line exceeds the result budget; use run_shell/python to slice it]"


def _render_lines(lines: list[str], start: int, end: int, budget: int) -> tuple[str, int]:
    """Render numbered lines ``start..end`` (1-based, inclusive) within ``budget``.

    Returns the rendered text and the last line that was actually rendered.
    """
    parts: list[str] = []
    used = 0
    last = start - 1
    for index in range(start, end + 1):
        piece = f"{index}: {lines[index - 1]}"
        cost = _json_cost(piece)
        if cost > budget:
            piece = _clip_line(piece, budget)
            cost = _json_cost(piece)
        if parts and used + cost > budget:
            break
        parts.append(piece)
        used += cost
        last = index
        if used >= budget:
            break
    return "".join(parts), last


def _range_note(start: int, end: int, last: int) -> str:
    if last >= end:
        return ""
    return (
        f"\n[range clipped to fit the tool-result budget: lines {start}-{last} of the requested "
        f"{start}-{end} were returned. Call read_range(start={last + 1}, end={end}) for the rest; "
        "do not repeat the lines you already have.]"
    )


def read_file(ctx: ToolContext, args: dict[str, Any]) -> str:
    workspace = _workspace(ctx)
    path = workspace.resolve(args.get("path", ""))
    if not path.is_file():
        raise FileNotFoundError(f"file not found: {args.get('path')}")
    content = redact_text(path.read_text(encoding="utf-8", errors="replace"))
    lines = content.splitlines(keepends=True)
    offset = max(int(args.get("offset") or 1), 1)
    limit = int(args.get("limit") or 400)
    start = offset
    end = min(offset + limit - 1, len(lines))
    label = str(args.get("path") or "")
    entry = _file_entry(ctx, str(path), content)
    if start <= end and _covered(entry, start, end):
        return _truncate(
            f"[read_file] {label}: lines {start}-{end} were already read earlier in this run. "
            "Reuse that content instead of re-reading; request a different range only if you need new lines."
        )
    body, last = _render_lines(lines, start, end, _read_budget_chars())
    head = f"{label} ({len(lines)} lines)"
    overlap_note = ""
    if start <= end and _overlaps(entry, start, end):
        overlap_note = "\n[read ledger] This range overlaps lines already read; avoid re-reading unchanged ranges."
    if last >= start:
        # Record only what the model actually received, so a later request for the
        # clipped remainder is served instead of being refused as "already read".
        _record(entry, start, last)
    rendered = f"{head}\n{body}{_range_note(start, end, last)}{overlap_note}" if body else f"{head} is empty"
    return _truncate(rendered)


def read_range(ctx: ToolContext, args: dict[str, Any]) -> str:
    workspace = _workspace(ctx)
    path = workspace.resolve(args.get("path", ""))
    if not path.is_file():
        raise FileNotFoundError(f"file not found: {args.get('path')}")
    content = redact_text(path.read_text(encoding="utf-8", errors="replace"))
    lines = content.splitlines(keepends=True)
    start = max(int(args.get("start") or 1), 1)
    end = int(args.get("end") or (start + 119))
    if end < start:
        start, end = end, start
    end = min(end, len(lines))
    label = str(args.get("path") or "")
    entry = _file_entry(ctx, str(path), content)
    if start <= end and _covered(entry, start, end):
        return _truncate(
            f"[read_range] {label}: lines {start}-{end} were already read earlier in this run. "
            "Reuse that content instead of re-reading; request a different range only if you need new lines."
        )
    body, last = _render_lines(lines, start, end, _read_budget_chars())
    head = f"{label} (range {start}-{end} / {len(lines)} lines)"
    overlap_note = ""
    if start <= end and _overlaps(entry, start, end):
        overlap_note = "\n[read ledger] This range overlaps lines already read; avoid re-reading unchanged ranges."
    if last >= start:
        _record(entry, start, last)
    rendered = f"{head}\n{body}{_range_note(start, end, last)}{overlap_note}" if body else f"{head} (empty range)"
    return _truncate(rendered)


def search_symbol(ctx: ToolContext, args: dict[str, Any]) -> str:
    from harness import repoindex

    query = args.get("name") or args.get("query") or ""
    kind = str(args.get("kind") or "").strip()
    hits = repoindex.search_symbols(ctx.workspace, query, kind=kind, limit=int(args.get("limit") or 30))
    if not hits:
        index = repoindex.get_index(ctx.workspace)
        return (
            f"symbol '{query}' not found. Indexed {len(index['files'])} files / "
            f"{len([s for s in index['symbols'] if s['kind'] != 'import'])} symbols. "
            "Try a shorter query or grep."
        )
    rows = [f"{s['path']}:{s['line']}  {s['name']}  {s.get('sig') or s['kind']}" for s in hits]
    return _truncate(f"symbol '{query}' matched {len(hits)}:\n" + "\n".join(rows))


def write_file(ctx: ToolContext, args: dict[str, Any]) -> str:
    workspace = _workspace(ctx)
    path = args.get("path", "")
    content = args.get("content", "")
    existed = workspace.resolve(path).exists()
    workspace.write_text(path, content)
    return f"{'overwrote' if existed else 'created'} {path} ({len(content)} chars)"


def _apply_search_replace_blocks(src: str, text: str) -> tuple[str | None, str | None]:
    pattern = re.compile(r"<{5,9}\s*SEARCH\s*\n(.*?)\n={5,9}\s*\n(.*?)\n>{5,9}\s*REPLACE", re.S)
    blocks = pattern.findall(text or "")
    if not blocks:
        return None, None
    out = src
    for old, new in blocks:
        if old == "":
            return None, "SEARCH block is empty"
        dst, count = _eol_replace(out, old, new, False)
        if count == 0 or dst is None:
            return None, f"SEARCH snippet not found:\n{old[:300]}"
        if count > 1:
            return None, f"SEARCH snippet matched {count} positions"
        out = dst
    return out, None


def _apply_unified_diff(src: str, diff_text: str) -> tuple[str | None, str | None]:
    sr_src, sr_err = _apply_search_replace_blocks(src, diff_text)
    if sr_src is not None or sr_err is not None:
        return sr_src, sr_err
    lines = diff_text.splitlines()
    hunks = []
    current = None
    for line in lines:
        if line.startswith("--- ") or line.startswith("+++ "):
            continue
        match = re.match(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
        if match:
            current = {
                "old_start": int(match.group(1)),
                "old_len": int(match.group(2) or 1),
                "lines": [],
            }
            hunks.append(current)
            continue
        if current is not None and (line.startswith((" ", "+", "-")) or line == ""):
            current["lines"].append(line if line else " ")
    if not hunks:
        return None, (
            "unrecognized patch format. Use unified diff with @@ hunks or "
            "<<<<<<< SEARCH / ======= / >>>>>>> REPLACE blocks."
        )
    source_lines = src.splitlines(keepends=True)
    result = source_lines[:]
    eol = "\r\n" if "\r\n" in src else "\n"
    offset = 0
    for hunk in hunks:
        old_body = [line[1:] for line in hunk["lines"] if line.startswith((" ", "-"))]
        new_body = [line[1:] if line else "" for line in hunk["lines"] if line.startswith((" ", "+"))]

        def norm(value: str) -> str:
            return value.rstrip("\r\n")

        old_norm = [norm(line) for line in old_body]
        position = hunk["old_start"] - 1 + offset
        candidates = [position] + [position + d for d in range(1, 201)] + [position - d for d in range(1, 201)]
        applied_at = None
        for candidate in candidates:
            if candidate < 0 or candidate + len(old_norm) > len(result):
                continue
            window = [norm(line) for line in result[candidate : candidate + len(old_norm)]]
            if window == old_norm:
                applied_at = candidate
                break
        if applied_at is None:
            return None, (
                f"hunk cannot be applied: no context match near line {hunk['old_start']}. "
                "Regenerate the patch from the current file content."
            )
        result[applied_at : applied_at + len(old_norm)] = [line + eol for line in new_body]
        offset = applied_at - (hunk["old_start"] - 1) + (len(new_body) - len(old_norm))
    return "".join(result), None


def apply_patch(ctx: ToolContext, args: dict[str, Any]) -> str:
    if not APPLY_PATCH_ENABLED:
        raise ValueError("apply_patch is disabled")
    workspace = _workspace(ctx)
    path = workspace.resolve(args.get("path", ""))
    if not path.is_file():
        raise FileNotFoundError(f"file not found: {args.get('path')} (use write_file to create)")
    patch = args.get("patch") or args.get("diff") or ""
    if not patch.strip():
        raise ValueError("patch is empty")
    src = path.read_text(encoding="utf-8", errors="replace")
    new_src, error = _apply_unified_diff(src, patch)
    if error:
        raise ValueError(f"patch failed: {error}")
    if new_src == src:
        return f"patch applied but content unchanged: {args.get('path')}"
    workspace.write_text(args.get("path", ""), new_src or "")
    diff = list(difflib.unified_diff(src.splitlines(), (new_src or "").splitlines(), lineterm=""))
    added = sum(1 for line in diff if line.startswith("+") and not line.startswith("+++"))
    removed = sum(1 for line in diff if line.startswith("-") and not line.startswith("---"))
    return f"patched {args.get('path')} (+{added} / -{removed} lines)"


def _eol_replace(src: str, old: str, new: str, replace_all: bool) -> tuple[str | None, int]:
    """Replace ``old`` in ``src`` tolerating LF/CRLF differences.

    Untouched lines keep their original line endings, so editing one line of an LF
    file on Windows (or a CRLF file on any host) no longer rewrites the whole file's
    EOL style. Returns ``(new_src, match_count)``; ``(None, 0)`` when not found.
    """
    if not old:
        return None, 0

    def apply(target: str, needle: str, repl: str) -> str:
        return target.replace(needle, repl) if replace_all else target.replace(needle, repl, 1)

    count = src.count(old)
    if count:
        return apply(src, old, new), count
    old_lf = old.replace("\r\n", "\n").replace("\r", "\n")
    new_lf = new.replace("\r\n", "\n").replace("\r", "\n")
    if old_lf != old:
        # Caller sent CRLF inside a file that stores LF.
        count = src.count(old_lf)
        if count:
            return apply(src, old_lf, new_lf), count
    if "\r\n" in src:
        # Caller sent LF inside a file that stores CRLF.
        old_crlf = old_lf.replace("\n", "\r\n")
        if old_crlf != old:
            count = src.count(old_crlf)
            if count:
                new_crlf = new_lf.replace("\n", "\r\n")
                return apply(src, old_crlf, new_crlf), count
    return None, 0


def edit_file(ctx: ToolContext, args: dict[str, Any]) -> str:
    workspace = _workspace(ctx)
    path = workspace.resolve(args.get("path", ""))
    if not path.is_file():
        raise FileNotFoundError(f"file not found: {args.get('path')}")
    raw = path.read_bytes()
    try:
        src = raw.decode("utf-8")
    except UnicodeDecodeError:
        src = raw.decode("utf-8", errors="replace")
    old, new = args.get("old", "") or "", args.get("new", "") or ""
    dst, count = _eol_replace(src, old, new, bool(args.get("replace_all")))
    if count == 0 or dst is None:
        hint = _suggest_similar(
            src.replace("\r\n", "\n"),
            old.replace("\r\n", "\n").replace("\r", "\n"),
        )
        raise ValueError(f"old snippet not found\n{hint}")
    if count > 1 and not args.get("replace_all"):
        raise ValueError(f"old snippet matched {count} places; make it unique or pass replace_all=true")
    # Write bytes exactly as built (newline="") so the file's EOL style is preserved.
    workspace.write_text(args.get("path", ""), dst, newline="")
    replaced = count if args.get("replace_all") else 1
    return f"edited {args.get('path')}: replaced {replaced} (+{len(new)} / -{len(old)} chars)"


def _glob_to_re(pattern: str):
    pat = (pattern or "**/*").replace("\\", "/")
    out, index = [], 0
    while index < len(pat):
        if pat.startswith("**/", index):
            out.append("(?:.*/)?")
            index += 3
        elif pat.startswith("**", index):
            out.append(".*")
            index += 2
        elif pat[index] == "*":
            out.append("[^/]*")
            index += 1
        elif pat[index] == "?":
            out.append("[^/]")
            index += 1
        else:
            out.append(re.escape(pat[index]))
            index += 1
    return re.compile("^" + "".join(out) + "$")


def _search_files(base: str, pattern: str):
    regex = _glob_to_re(pattern)
    deadline = time.monotonic() + SEARCH_TIME_BUDGET
    hits, truncated = [], False
    for root, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in SEARCH_SKIP_DIRS)
        rel_dir = os.path.relpath(root, base).replace("\\", "/")
        prefix = "" if rel_dir == "." else rel_dir + "/"
        for name in sorted(files):
            rel = prefix + name
            if not regex.match(rel):
                continue
            hits.append((os.path.join(root, name), rel))
            if len(hits) >= SEARCH_MAX_FILES or time.monotonic() > deadline:
                truncated = True
                return hits, truncated
    return hits, truncated


def glob_files(ctx: ToolContext, args: dict[str, Any]) -> str:
    workspace = _workspace(ctx)
    matches, truncated = _search_files(str(workspace.root), args.get("pattern") or "**/*")
    rels = sorted(rel for _, rel in matches)[:200]
    tip = ""
    if truncated:
        tip = (
            f"\n[scan truncated at {SEARCH_MAX_FILES} files / {SEARCH_TIME_BUDGET}s; "
            "use a narrower pattern]"
        )
    return _truncate(f"matched {len(rels)} files:\n" + "\n".join(rels) + tip)


def grep_search(ctx: ToolContext, args: dict[str, Any]) -> str:
    workspace = _workspace(ctx)
    try:
        regex = re.compile(args.get("pattern", ""))
    except re.error as exc:
        raise ValueError(f"invalid regex: {exc}")
    files, truncated = _search_files(str(workspace.root), args.get("include") or "**/*")
    want_content = bool(args.get("content"))
    by_file: dict[str, list[tuple[int, str]]] = {}
    total = 0
    for path, rel in files:
        try:
            if os.path.getsize(path) > SEARCH_MAX_FILE_BYTES:
                continue
            with open(path, "r", encoding="utf-8", errors="ignore") as handle:
                for index, line in enumerate(handle, 1):
                    if not regex.search(line):
                        continue
                    total += 1
                    if total <= GREP_MAX_HITS:
                        by_file.setdefault(rel, []).append((index, line.strip()[:160]))
        except (OSError, UnicodeError):
            continue
    blocks = []
    chars = 0
    for rel, items in by_file.items():
        if want_content:
            items = [(index, redact_text(text)) for index, text in items]
            body = "\n".join(f"{rel}:{index}: {text}" for index, text in items)
        else:
            nums = ", ".join(str(index) for index, _ in items[:20])
            more = f" ...(+{len(items) - 20} lines)" if len(items) > 20 else ""
            body = f"{rel}: {nums}{more}"
        if chars + len(body) > GREP_MAX_CHARS:
            blocks.append("... [too many matches; narrow the include pattern or regex]")
            break
        blocks.append(body)
        chars += len(body) + 1
    head = f"{total} matches / {len(by_file)} files"
    if total > GREP_MAX_HITS:
        head += f" (showing first {GREP_MAX_HITS})"
    if not want_content and by_file:
        head += "\n(only line numbers are shown; pass content=true for the matched text)"
    tip = ""
    if truncated:
        tip = f"\n[scan truncated at {SEARCH_MAX_FILES} files / {SEARCH_TIME_BUDGET}s]"
    return _truncate(head + "\n" + ("\n".join(blocks) if blocks else "(no matches)") + tip)


def _failure_digest(stderr: str, stdout: str) -> str:
    text = (stderr or "") + "\n" + (stdout or "")
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    if not lines:
        return ""
    picked = []
    for line in lines:
        text_line = line.strip()
        if (
            text_line.startswith(("E ", "ERROR"))
            or "AssertionError" in text_line
            or re.match(r"^\w*(Error|Exception)\b", text_line)
            or "FAILED" in text_line
            or "error:" in text_line.lower()
        ):
            picked.append(text_line[:240])
    if not picked:
        picked = [line.strip()[:240] for line in lines[-3:]]
    return "\n".join(f"  - {item}" for item in list(dict.fromkeys(picked))[:5])


def _decode_child_output(raw: bytes) -> str:
    if not raw:
        return ""
    encodings = ["utf-8"]
    local = locale.getpreferredencoding(False)
    if local and local.replace("-", "").lower() not in ("utf8",):
        encodings.append(local)
    for encoding in encodings:
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def _test_digest_block(stdout: str, stderr: str) -> str:
    try:
        from harness import repair

        parsed = repair.parse_pytest((stdout or "") + "\n" + (stderr or ""))
        failures = parsed.get("failures") or []
        failed = (parsed.get("summary") or {}).get("failed", 0)
        errors = (parsed.get("summary") or {}).get("errors", 0)
        if not failures and not failed and not errors:
            return ""
        lines = ["[structured test failure digest]"]
        if parsed.get("summary"):
            lines.append(
                f"- summary: {parsed['summary']['failed']} failed / {parsed['summary']['passed']} passed"
                + (f" / {errors} errors" if errors else "")
            )
        for failure in failures[:8]:
            loc = f" @ {failure['locations'][0]}" if failure.get("locations") else ""
            lines.append(f"- FAILED {failure['node']}{loc}  {failure.get('exc') or ''}: {(failure.get('error') or '')[:150]}")
            for assertion in (failure.get("asserts") or [])[:2]:
                lines.append(f"  assert: {assertion[:180]}")
        return "\n".join(lines)
    except Exception:
        return ""


def is_test_command(command: str) -> bool:
    from harness import repair

    return repair.is_test_command(command)


_BLOCKED_COMMANDS = (
    "del /f /s /q c:\\",
    "rd /s /q c:\\",
    "remove-item -recurse -force c:\\",
    "format ",
    "mkfs",
    "dd if=",
    "shutdown",
    "reboot",
    ":(){",
    "fork()",
    "> /dev/sda",
    "dd of=/dev/",
    "> /etc/passwd",
    "> /etc/shadow",
    ">> /etc/passwd",
    ">> /etc/shadow",
    "> /etc/sudoers",
)

# Destructive commands aimed at a critical top-level directory itself. Subpaths
# (e.g. /root/some/project/tmp) stay allowed so normal cleanup keeps working.
_CRITICAL_DELETE_RE = re.compile(
    r"(?i)\b(?:rm\s+(?:-[a-z]*[rf][a-z]*\s+)+|rmdir\s+)(/etc|/usr|/var|/boot|/bin|/sbin|/lib|/lib64|/dev|/proc|/sys|/root|/home)\s*(?:$|[\"'`;|&])"
)
_ROOT_WIPE_RE = re.compile(r"(?i)\b(?:rm\s+(?:-[a-z]*[rf][a-z]*\s+)+|chmod\s+(?:-[a-z]+\s+)*777\s+)/\s*(?:$|[\"'`;|&])")


def _is_blocked_command(command: str) -> bool:
    lowered = command.lower()
    if any(pattern in lowered for pattern in _BLOCKED_COMMANDS):
        return True
    return bool(_CRITICAL_DELETE_RE.search(command) or _ROOT_WIPE_RE.search(command))

_HEREDOC_RE = re.compile(r"<<-?\s*['\"]?[A-Za-z_][A-Za-z0-9_]*['\"]?\s*\r?\n")
_TAIL_PIPE_RE = re.compile(r"(?is)^(.*?)\|\s*tail\s+(?:-n\s*|-)?(\d+)\s*$")
_HEAD_PIPE_RE = re.compile(r"(?is)^(.*?)\|\s*head\s+(?:-n\s*|-)?(\d+)\s*$")
_CAT_RE = re.compile(r"(?is)^\s*cat\s+([^\s|&<>]+)\s*$")


def normalize_shell_command(command: str) -> str:
    """Adapt common Unix-only pipes to the native Windows cmd.exe shell.

    This keeps Windows runs from wasting a step on ``'tail' is not recognized``
    while leaving every other command untouched.
    """
    if os.name != "nt":
        return command
    if _HEREDOC_RE.search(command):
        # cmd.exe cannot parse POSIX heredocs; fail fast with an actionable
        # message instead of a cryptic "syntax of the command is incorrect".
        raise ValueError(
            "POSIX heredocs (`<<EOF`) are not supported by the Windows shell. "
            "Write the script to a file (write_file) and run it, or use a single "
            "inline command; delete any temporary script when you are done."
        )
    for pattern, selector in ((_TAIL_PIPE_RE, "Last"), (_HEAD_PIPE_RE, "First")):
        match = pattern.match(command)
        if match:
            base = match.group(1).strip()
            count = max(0, int(match.group(2)))
            if base:
                return f'{base} | powershell -NoProfile -Command "$input | Select-Object -{selector} {count}"'
    match = _CAT_RE.match(command)
    if match:
        return f"type {match.group(1)}"
    return command


def _shell_timeout(args: dict[str, Any]) -> float:
    try:
        requested = float(args.get("timeout") or 0)
    except (TypeError, ValueError):
        requested = 0.0
    if requested <= 0:
        return SHELL_TIMEOUT
    return max(5.0, min(requested, SHELL_TIMEOUT_MAX))


def _apply_child_limits() -> None:
    """Clamp resource limits for a shell child (POSIX).

    Runs in the forked child before exec. Only simple setrlimit syscalls are
    used so it is safe under threads. ``0`` disables a limit.
    """
    if os.name == "nt":
        return
    try:
        import resource
    except ImportError:
        return

    def clamp(name: str, value: int) -> None:
        if value <= 0:
            return
        which = getattr(resource, name, None)
        if which is None:
            return
        try:
            _soft, hard = resource.getrlimit(which)
            if hard != resource.RLIM_INFINITY:
                value = min(value, hard)
            new_hard = resource.RLIM_INFINITY if hard == resource.RLIM_INFINITY else min(value, hard)
            resource.setrlimit(which, (value, new_hard))
        except (ValueError, OSError):
            pass

    clamp("RLIMIT_NOFILE", SHELL_LIMIT_NOFILE)
    clamp("RLIMIT_NPROC", SHELL_LIMIT_NPROC)
    clamp("RLIMIT_FSIZE", SHELL_LIMIT_FSIZE_MB * 1024 * 1024)
    clamp("RLIMIT_AS", SHELL_LIMIT_MEM_MB * 1024 * 1024)
    clamp("RLIMIT_CPU", SHELL_LIMIT_CPU_SEC)


def _shell_popen_kwargs() -> dict[str, Any]:
    """Run the shell in its own process group so timeout handling can never
    signal the API server's process group (which would kill the service)."""
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True, "preexec_fn": _apply_child_limits}


def _is_peer_escape(resolved: Path, root: Path) -> bool:
    """True when a path resolves outside root but into a peer/ancestor work tree.

    File tools already raise via SafeWorkspace, but shell commands only get their
    cwd set and could cd/cp into sibling directories (observed: an agent copied a
    peer evaluation site). We block only the peer/ancestor tree (siblings of the
    workspace and of its parent), not /usr, /tmp or the project repo, so normal
    builds keep working.
    """
    try:
        if resolved == root or root in resolved.parents:
            return False
    except Exception:
        return False
    guards = []
    parent = root.parent
    for candidate in (parent, parent.parent):
        try:
            if candidate and str(candidate) not in ("/", ""):
                guards.append(candidate)
        except Exception:
            continue
    for guard in guards:
        if resolved == guard or guard in resolved.parents:
            return True
    return False


def _is_windows_non_path(token: str) -> bool:
    """True for tokens that are never real absolute paths on Windows.

    Windows CLI switches (``dir /b``, ``findstr /n /r``, ``icacls /T /inheritance:r``),
    regex literals (``matchAll(/([.#].../``) and script expressions
    (``pathlib.Path('a')/'b'``) all start with ``/``. Treating them as POSIX
    absolute paths resolved them against the current drive and wrongly reported a
    peer-directory escape whenever the workspace sat under a drive root.
    POSIX keeps the original strict behaviour.
    """
    if os.name != "nt":
        return False
    return token.startswith("/")


_SHELL_WRITE_MARKERS = re.compile(
    r"(?is)(?:"
    r"\b(?:set-content|add-content|out-file|new-item|copy-item|move-item|rename-item|"
    r"remove-item|clear-content|tee-object|tee|cp|mv|rm|rmdir|mkdir|touch|install|ln|chmod|chown)\b"
    r"|\b(?:write_text|write_bytes|writefile|writefilesync|appendfilesync|unlink|rmtree|"
    r"os\.remove|os\.rename|shutil\.(?:copy|move|rmtree)|fs\.(?:write|unlink|rm)|"
    r"open\s*\([^)]*,\s*['\"][wax])"
    r"|(?<![0-9&])>{1,2}(?![&])"
    r")"
)


def _shell_path_candidates(command: str) -> list[str]:
    tokens: list[str] = []
    for raw in re.split(r"[\s;|&()<>`]+", command or ""):
        token = raw.strip().strip("'\"")
        if token and not token.startswith("-"):
            tokens.append(token)
    tokens.extend(re.findall(r"(?<![\w./-])(/[^\s;|&()<>`'\"]+)", command or ""))
    tokens.extend(re.findall(r"(?<![\w./-])([A-Za-z]:[\\/][^\s;|&()<>`'\"]+)", command or ""))
    tokens.extend(re.findall(r"(?:\.\./)+[^\s;|&()<>`'\"]+", command or ""))
    return tokens


def _guard_shell_writes(command: str, root: Path) -> None:
    """Hard-fail shell commands that write outside the session workspace.

    Reads of system paths remain allowed (toolchains need them); writes are
    restricted to the unique workspace root, matching SafeWorkspace for file
    tools. Disable with HAOYUAN_SANDBOX_WRITE_GUARD=0.
    """
    if os.getenv("HAOYUAN_SANDBOX_WRITE_GUARD", "1").strip().lower() in {"0", "false", "no", "off"}:
        return
    if not _SHELL_WRITE_MARKERS.search(command or ""):
        return
    try:
        base = Path(root).resolve()
    except Exception:
        return
    devnull = {"nul", "/dev/null", os.devnull}
    for token in _shell_path_candidates(command):
        looks_path = (
            token.startswith(("/", "~"))
            or re.match(r"^[A-Za-z]:[\\/]", token)
            or ".." in token
        )
        if not looks_path:
            continue
        if _is_windows_non_path(token):
            continue
        if token.strip("'\"").lower() in devnull:
            continue
        try:
            candidate = Path(token).expanduser()
            resolved = candidate.resolve() if candidate.is_absolute() else (base / candidate).resolve()
        except Exception:
            continue
        if resolved == base or base in resolved.parents:
            continue
        if str(resolved).lower() in devnull:
            continue
        raise ValueError(
            "blocked by workspace policy: write operation targets a path outside the session "
            f"workspace ({token}). Only write inside the workspace root; use a relative path there."
        )


def _guard_shell_escape(command: str, root: Path) -> None:
    """Reject shell commands that touch peer/ancestor directories outside the
    session workspace. Disable with HAOYUAN_SHELL_SIBLING_GUARD=0."""
    if os.getenv("HAOYUAN_SHELL_SIBLING_GUARD", "1").strip() in {"0", "false", "False", "no", "off"}:
        return
    try:
        root = Path(root).resolve()
    except Exception:
        return
    candidates: list[str] = []
    for raw in re.split(r"[\s;|&()<>`]+", command or ""):
        token = raw.strip().strip("'\"")
        if not token or token.startswith("-"):
            continue
        if (
            token.startswith("/")
            or token.startswith("~")
            or ".." in token
            or re.match(r"^[A-Za-z]:[\\/]", token)
        ):
            candidates.append(token)
    candidates.extend(re.findall(r"(?<![\w./-])(/[^\s;|&()<>`'\"]+)", command or ""))
    candidates.extend(re.findall(r"(?<![\w./-])([A-Za-z]:[\\/][^\s;|&()<>`'\"]+)", command or ""))
    candidates.extend(re.findall(r"(?:\.\./)+[^\s;|&()<>`'\"]+", command or ""))
    seen: set[str] = set()
    for token in candidates:
        if token in seen:
            continue
        seen.add(token)
        if _is_windows_non_path(token):
            continue
        try:
            path = Path(token).expanduser()
            resolved = path.resolve() if path.is_absolute() else (root / path).resolve()
        except Exception:
            continue
        if _is_peer_escape(resolved, root):
            raise ValueError(
                "blocked by workspace policy: path resolves outside the session workspace "
                f"into a peer directory ({token}). Stay inside your own workspace; never read "
                "or copy sibling/peer artifacts."
            )


def _defer_self_restart(ctx: ToolContext, command: str) -> str | None:
    """Queue a restart of the hosting service instead of killing the live run.

    See ``core.self_restart``: running ``systemctl restart haoyuan`` inside a
    task terminates the API that owns the task, and boot auto-resume then keeps
    replaying the same command forever.
    """
    if os.getenv("HAOYUAN_SELF_RESTART_GUARD", "1").strip().lower() in {"0", "false", "no", "off"}:
        return None
    if not self_restart.is_self_restart_command(command):
        return None
    session_id = str((ctx.session or {}).get("id") or "")
    self_restart.request_restart(
        session_id=session_id,
        command=command,
        reason="agent requested a restart of the hosting service",
    )
    return (
        "[self-restart guard] This command was not executed because it would restart or stop the "
        "HaoYuan service that is running this task. Doing that kills the live run and triggers an "
        "automatic resume loop.\n"
        "A restart has been queued and will run automatically after this task finishes. Do NOT run "
        "systemctl/pkill/kill or a deploy restart script again, and do not wait for or verify the "
        "restart in this task. Run any build/commit steps separately, then finish now with a short "
        "summary; the service will come back with the new code on its own. If the user really meant "
        "to stop the service, they should do that from an external shell."
    )


def run_shell(ctx: ToolContext, args: dict[str, Any]) -> str:
    command = args.get("command", "")
    if not command.strip():
        raise ValueError("command is empty")
    if _is_blocked_command(command):
        raise ValueError("command blocked by safety policy: catastrophic pattern detected")
    deferred = _defer_self_restart(ctx, command)
    if deferred is not None:
        return deferred
    workspace = _workspace(ctx)
    _guard_shell_escape(command, workspace.root)
    _guard_shell_writes(command, workspace.root)
    workdir = str(args.get("workdir") or args.get("cwd") or "").strip()
    cwd = str(workspace.resolve(workdir)) if workdir else str(workspace.root)
    env = _child_env()
    timeout = _shell_timeout(args)
    adapted = normalize_shell_command(command)
    if bool(args.get("background")):
        harness = getattr(getattr(ctx, "runtime", None), "harness", None)
        jobs = getattr(harness, "jobs", None)
        if jobs is None:
            raise ValueError("background jobs are not available in this runtime")
        background_timeout = timeout if args.get("timeout") else None
        info = jobs.start(
            ctx.session,
            adapted,
            cwd,
            env,
            _shell_popen_kwargs(),
            timeout=background_timeout,
        )
        return (
            f"[background] started {info['job_id']} (pid {info['pid']})\n"
            f"log: {info['output_path']}\n"
            "You will be notified when it finishes. Do not poll; continue with independent "
            "work or end the turn. Use the job tool to read output or stop it."
        )
    process = subprocess.Popen(
        adapted,
        shell=True,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        **_shell_popen_kwargs(),
    )
    try:
        stdout_raw, stderr_raw = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                capture_output=True,
            )
        else:
            try:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass
            except Exception:
                process.kill()
        try:
            stdout_raw, stderr_raw = process.communicate(timeout=10)
        except Exception:
            stdout_raw, stderr_raw = b"", b""
        partial = _decode_child_output(stdout_raw)
        return _truncate(
            f"$ {command}\n[timeout after {int(timeout)}s; process tree terminated]"
            + (("\n" + partial.strip()[-2000:]) if partial.strip() else "")
        )
    stdout = _decode_child_output(stdout_raw)
    stderr = _decode_child_output(stderr_raw)
    out = stdout + (("\n[stderr] " + stderr) if stderr else "")
    head = f"$ {command}\n[exit {process.returncode}]"
    if adapted != command:
        head += f"\n[windows shell adapter] {adapted}"
    if process.returncode != 0:
        digest = _failure_digest(stderr, stdout)
        if digest:
            head += f"\n[key error lines]\n{digest}"
    body = _truncate(head + "\n" + (out.strip() or "(no output)"))
    if process.returncode != 0 and is_test_command(command):
        block = _test_digest_block(stdout, stderr)
        if block:
            body += "\n" + block
    return body


# Strict allowlist for the read-only inspection shell (see run_shell_readonly).
_READONLY_EXECUTABLES = frozenset({
    "ls", "cat", "head", "tail", "wc", "nl", "file", "stat", "du", "df", "free",
    "uptime", "uname", "hostname", "id", "whoami", "groups", "getent", "ps",
    "pstree", "pgrep", "pidof", "ss", "netstat", "lsof", "mount", "lsblk", "blkid",
    "which", "whereis", "type", "command", "printenv", "env", "date", "nproc",
    "lscpu", "lsmod", "dpkg", "rpm", "apk", "snap", "pip", "pip3", "npm", "node",
    "python", "python3", "git", "systemctl", "service", "journalctl", "dmesg",
    "find", "tree", "sort", "uniq", "cut", "tr", "grep", "egrep", "fgrep", "jq",
    "xxd", "md5sum", "sha256sum", "lsb_release", "hostnamectl", "resolvectl",
    "dig", "nslookup", "host", "nvidia-smi", "docker", "kubectl", "java", "go",
})
_READONLY_DENY_TOKENS = frozenset({
    "rm", "mv", "cp", "dd", "tee", "chmod", "chown", "chgrp", "ln", "mkdir",
    "rmdir", "touch", "truncate", "install", "apt", "apt-get", "yum", "dnf",
    "pacman", "add", "remove", "purge", "upgrade", "start", "stop", "restart",
    "reload", "daemon-reload", "daemon-reexec", "enable", "disable", "mask",
    "unmask", "kill", "killall", "pkill", "reboot", "shutdown", "poweroff",
    "halt", "sudo", "su", "eval", "source", "exec", "xargs", "push", "pull",
    "fetch", "commit", "reset", "clean", "checkout", "switch", "merge", "rebase",
    "clone", "init", "config", "set", "unset", "run", "build", "rmi", "prune",
    "apply", "delete", "edit", "create", "scale", "patch", "replace", "drain",
    "cordon", "annotate", "system",
})
_READONLY_FORBIDDEN_CHARS = re.compile(r"[;&|<>`$\n\r\\]")
_PKG_READONLY_FLAGS = {
    "dpkg": {"-l", "--list", "-s", "--status", "-L", "--listfiles", "-S", "--search",
             "--get-selections", "--version", "--print-architecture"},
    "rpm": {"-q", "-qa", "--query", "-qi", "-ql", "-qc", "-qf", "--version", "-V"},
    "apk": {"info", "list", "search", "policy", "version", "-v"},
    "snap": {"list", "info", "version"},
}
_GIT_READONLY_SUBS = {"status", "log", "show", "diff", "branch", "rev-parse",
                      "ls-files", "remote", "blame", "describe", "cat-file",
                      "count-objects", "fsck", "help", "version"}
_GIT_MUTATING_FLAGS = {"-d", "-D", "-m", "-M", "-c", "-C", "--delete", "--move",
                       "--copy", "-f", "--force", "--hard"}
_VERSION_ONLY_EXES = {"python", "python3", "node", "java", "go"}


def _validate_readonly_command(command: str) -> None:
    """Reject anything that could change state; only simple inspection commands pass."""
    if not command.strip():
        raise ValueError("command is empty")
    if _READONLY_FORBIDDEN_CHARS.search(command):
        raise ValueError(
            "read-only shell accepts a single simple command only: shell operators "
            "(; & | < > ` $ \\ newline) are not allowed. Use pgrep/grep/find directly."
        )
    import shlex

    try:
        tokens = shlex.split(command)
    except ValueError as exc:
        raise ValueError(f"cannot parse command: {exc}")
    if not tokens:
        raise ValueError("command is empty")
    exe = os.path.basename(tokens[0]).lower()
    if exe not in _READONLY_EXECUTABLES:
        raise ValueError(f"'{exe}' is not allowed in the read-only shell")
    rest = tokens[1:]
    for tok in rest:
        lowered = tok.lower()
        base = os.path.basename(lowered) or lowered
        if lowered in _READONLY_DENY_TOKENS or base in _READONLY_DENY_TOKENS:
            raise ValueError(f"mutating token '{tok}' is not allowed in the read-only shell")
        if lowered.startswith(("-exec", "-delete", "-ok", "-fprint")):
            raise ValueError(f"'{tok}' is not allowed in the read-only shell")
    if exe in _VERSION_ONLY_EXES and not any(
        tok in {"-v", "--version", "-version", "version", "-h", "--help"} for tok in rest
    ):
        raise ValueError(f"'{exe}' in the read-only shell only supports --version/--help")
    if exe in _PKG_READONLY_FLAGS:
        allowed = _PKG_READONLY_FLAGS[exe]
        for tok in rest:
            if tok.startswith("-") and tok not in allowed:
                raise ValueError(f"'{tok}' is not an allowed {exe} read-only flag")
    if exe == "git":
        sub = next((tok for tok in rest if not tok.startswith("-")), "")
        if sub not in _GIT_READONLY_SUBS:
            raise ValueError(f"git subcommand '{sub or '(none)'}' is not read-only")
        if any(tok in _GIT_MUTATING_FLAGS for tok in rest):
            raise ValueError("mutating git flag is not allowed in the read-only shell")


def run_shell_readonly(ctx: ToolContext, args: dict[str, Any]) -> str:
    """Run a strictly read-only inspection command (which/ps/ls/systemctl status...)."""
    command = str(args.get("command") or "")
    _validate_readonly_command(command)
    return run_shell(ctx, {"command": command, "timeout": args.get("timeout")})


def job_tool(ctx: ToolContext, args: dict[str, Any]) -> str:
    harness = getattr(getattr(ctx, "runtime", None), "harness", None)
    jobs = getattr(harness, "jobs", None)
    if jobs is None:
        raise ValueError("background jobs are not available in this runtime")
    action = str(args.get("action") or "list").strip().lower()
    session_id = ctx.session_id
    if action == "list":
        return jobs.describe(session_id)
    job_id = str(args.get("job_id") or "").strip()
    if not job_id:
        raise ValueError("job_id is required for output/stop")
    if action == "output":
        try:
            max_chars = int(args.get("max_chars") or 4000)
        except (TypeError, ValueError):
            max_chars = 4000
        return jobs.read_output(session_id, job_id, max_chars)
    if action == "stop":
        return jobs.stop(session_id, job_id)
    raise ValueError(f"unsupported job action: {action}")


def git_tool(ctx: ToolContext, args: dict[str, Any]) -> str:
    action = args.get("action", "status")
    extra = args.get("args", "")
    allowed = {
        "status", "diff", "add", "commit", "log", "branch", "checkout", "stash",
        "show", "restore", "rev-parse", "ls-files", "blame",
    }
    if action not in allowed:
        raise ValueError(f"unsupported git action {action}; allowed: {sorted(allowed)}")
    return run_shell(ctx, {"command": f"git {action}" + (f" {extra}" if extra else "")})


def list_dir(ctx: ToolContext, args: dict[str, Any]) -> str:
    workspace = _workspace(ctx)
    items = workspace.list_dir(args.get("path", "."))
    target = args.get("path") or "."
    lines = []
    for item in items:
        if item["type"] == "dir":
            lines.append(f"{item['name']}/")
        else:
            lines.append(f"{item['name']}  ({item['size']}B)")
    return _truncate(f"{target} ({len(items)} items):\n" + "\n".join(lines))


def delete_path(ctx: ToolContext, args: dict[str, Any]) -> str:
    return _workspace(ctx).delete(args.get("path", ""), recursive=bool(args.get("recursive")))


def move_path(ctx: ToolContext, args: dict[str, Any]) -> str:
    return _workspace(ctx).move(args.get("src", ""), args.get("dst", ""))


def multi_edit(ctx: ToolContext, args: dict[str, Any]) -> str:
    edits = args.get("edits")
    if not isinstance(edits, list) or not edits:
        raise ValueError("edits must be a non-empty array")
    workspace = _workspace(ctx)
    by_file: dict[str, dict[str, Any]] = {}
    order = []
    for edit in edits:
        rel = edit.get("path")
        if not rel:
            raise ValueError("each edit requires path")
        path = workspace.resolve(rel)
        if str(path) not in by_file:
            if not path.is_file():
                raise FileNotFoundError(f"file not found: {rel}")
            raw = path.read_bytes()
            try:
                src = raw.decode("utf-8")
            except UnicodeDecodeError:
                src = raw.decode("utf-8", errors="replace")
            by_file[str(path)] = {"rel": rel, "src": src, "raw": raw, "path": path}
            order.append(str(path))
        info = by_file[str(path)]
        old, raw_new = edit.get("old", ""), edit.get("new", "")
        new = raw_new
        dst, count = _eol_replace(info["src"], old, new, bool(edit.get("replace_all")))
        if count == 0 or dst is None:
            raise ValueError(f"{rel}: old snippet not found\n{_suggest_similar(info['src'], old)}")
        if count > 1 and not edit.get("replace_all"):
            raise ValueError(f"{rel}: old snippet matched {count} places")
        info["src"] = dst
    written: list[str] = []
    try:
        for path in order:
            info = by_file[path]
            workspace.write_text(info["rel"], info["src"], newline="")
            written.append(path)
    except Exception:
        for path in written:
            try:
                by_file[path]["path"].write_bytes(by_file[path]["raw"])
            except OSError:
                pass
        raise
    return f"atomic edit complete: {len(edits)} edits across {len(order)} files"


_PROJECT_MARKERS = (
    ("package.json", "Node/frontend"),
    ("pyproject.toml", "Python"),
    ("requirements.txt", "Python"),
    ("go.mod", "Go"),
    ("pom.xml", "Java/Maven"),
    ("Cargo.toml", "Rust"),
    ("CMakeLists.txt", "C/C++"),
    ("vite.config.js", "Vite"),
    ("vite.config.ts", "Vite"),
    ("Dockerfile", "Docker"),
    ("docker-compose.yml", "Docker Compose"),
    ("Makefile", "Make"),
    ("AGENTS.md", "Agent conventions"),
    ("CLAUDE.md", "Agent conventions"),
    ("PROJECT.md", "Project memory"),
    ("pytest.ini", "pytest"),
    ("package-lock.json", "npm"),
    ("pnpm-lock.yaml", "pnpm"),
    ("yarn.lock", "yarn"),
)


def project_scan(ctx: ToolContext, args: dict[str, Any]) -> str:
    workspace = _workspace(ctx)
    base = str(workspace.root)
    top, markers = [], []
    for name in sorted(os.listdir(base)):
        full = os.path.join(base, name)
        top.append(f"{name}/" if os.path.isdir(full) else name)
        for marker, tech in _PROJECT_MARKERS:
            if name == marker:
                markers.append((marker, tech))
    techs = sorted({tech for _, tech in markers})
    hints = []
    package = os.path.join(base, "package.json")
    if os.path.isfile(package):
        try:
            data = json.loads(open(package, "r", encoding="utf-8").read())
            scripts = list((data.get("scripts") or {}).keys())
            priority = ["dev", "test", "lint", "build", "typecheck", "format"]
            hints = [f"npm run {name}" for name in priority if name in scripts]
            hints += [f"npm run {name}" for name in scripts if name not in priority]
        except (OSError, ValueError):
            pass
    if "Python" in techs and "pytest.ini" in [marker for marker, _ in markers]:
        hints.append("python -m pytest")
    lines = [
        f"project root: {base}",
        f"detected stack: {', '.join(techs) if techs else 'no standard marker files'}",
        "top-level entries:\n  " + "\n  ".join(top[:60]),
        "suggested verification: " + (", ".join(hints[:8]) if hints else "use glob/grep to inspect further"),
    ]
    return _truncate("\n".join(lines))


def web_scaffold(ctx: ToolContext, args: dict[str, Any]) -> str:
    import shutil

    workspace = _workspace(ctx)
    rel = (args.get("path") or ".").strip() or "."
    base = workspace.resolve(rel)
    assets = base / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    source_dir = API_DIR / "assets" / "web"
    written, skipped = [], []
    for name in ("style.css", "app.js"):
        source = source_dir / name
        target = assets / name
        if target.exists() and not args.get("overwrite"):
            skipped.append(f"assets/{name}")
            continue
        if not source.is_file():
            return f"[web_scaffold] built-in design system missing: {source}"
        shutil.copyfile(source, target)
        written.append(f"assets/{name}")
    return "\n".join(
        [
            f"[web_scaffold] directory: {base}",
            "written: " + ", ".join(written) if written else "nothing written (files already exist)",
            "skipped: " + ", ".join(skipped) if skipped else "",
            "Include in every HTML page:",
            '  <link rel="stylesheet" href="assets/style.css">',
            '  <script src="assets/app.js"></script>',
            "Use classes: hero, kpi, sec, box, tw, cd, flow, code, callout, matrix, timeline, quote, topnav, nav.",
        ]
    )


_DEPLOY_SKIP = {".git", "node_modules", "dist", "build", "__pycache__", ".venv", "venv", "env1", ".haoyuan"}


def _deploy_audit(base: Path) -> list[str]:
    """Advisory checks for FastAPI static-hosting projects.

    Catches the three defects that silently break an otherwise polished site:
    a SPA without a deep-link fallback, a wildcard-CORS + credentials pairing
    browsers reject, and a missing robots/sitemap. Only runs when a FastAPI
    entry that mounts StaticFiles is present, so plain HTML deliverables are
    unaffected.
    """
    if not base.exists():
        return []
    root_dir = base if base.is_dir() else base.parent
    candidates: list[Path] = []
    if base.is_file():
        if base.suffix == ".py":
            candidates.append(base)
    else:
        for dirpath, dirs, files in os.walk(root_dir):
            dirs[:] = [d for d in dirs if d not in _DEPLOY_SKIP and not d.startswith(".")]
            depth = len(Path(dirpath).relative_to(root_dir).parts)
            if depth > 3:
                dirs[:] = []
                continue
            for name in files:
                if name.endswith(".py"):
                    candidates.append(Path(dirpath) / name)
            if len(candidates) > 400:
                break
    entries: list[Path] = []
    for path in candidates:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "FastAPI(" in text and "StaticFiles" in text:
            entries.append(path)
    if not entries:
        return []
    lines: list[str] = []
    for entry in entries[:4]:
        try:
            text = entry.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel = os.path.relpath(entry, root_dir)
        static_html = bool(re.search(r"StaticFiles\([^)]*html\s*=\s*True", text, re.S))
        has_fallback = ("index.html" in text) and any(
            key in text
            for key in ("SPAStaticFiles", "FileResponse", "HTTPException", "get_response")
        )
        wildcard = bool(re.search(r"allow_origins\s*=\s*\[\s*[\"']\*\s*[\"']\s*\]", text))
        credentials = "allow_credentials=True" in text.replace(" ", "")
        if static_html and not has_fallback:
            lines.append(
                f"- {rel}: StaticFiles(html=True) has no SPA fallback; deep client routes will 404. "
                "Add an index.html fallback for non-asset paths."
            )
        if wildcard and credentials:
            lines.append(
                f"- {rel}: allow_origins=['*'] with allow_credentials=True is rejected by browsers; "
                "use explicit origins or drop credentials."
            )
    for candidate_dir in ("dist", "public", "web/dist", "web/public"):
        directory = root_dir / candidate_dir
        if directory.is_dir():
            if not (directory / "robots.txt").exists():
                lines.append(f"- {candidate_dir}: missing robots.txt")
            if not (directory / "sitemap.xml").exists():
                lines.append(f"- {candidate_dir}: missing sitemap.xml")
            break
    if not lines:
        lines.append("- FastAPI static hosting looks conformant (SPA fallback / CORS / robots+sitemap).")
    return lines


_CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
_CSS_CLASS_RULE_RE = re.compile(r"\.([A-Za-z_][\w-]*)\s*\{([^{}]*)\}")
_CSS_ATTR_RULE_RE = re.compile(r"\[([A-Za-z_][\w-]*)(?:[~|^$*]?=[^\]]*)?\]\s*\{([^{}]*)\}")
_HIDDEN_DECL_RE = re.compile(
    r"(?:^|[;\s{])opacity\s*:\s*0(?:\.0+)?\s*(?:;|$)|(?:^|[;\s{])visibility\s*:\s*hidden\s*(?:;|$)"
)
_QUERY_SELECTOR_RE = re.compile(r"document\.querySelector(?:All)?\(\s*['\"`]([^'\"`]+)['\"`]\s*\)")
_REVEAL_SOURCE_EXTS = (".vue", ".html", ".htm", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx")
_REVEAL_SKIP_DIRS = {".git", "node_modules", "dist", "build", "__pycache__", ".venv", "venv", "env1", ".haoyuan"}


def _selector_uses_hidden_token(selector: str, kind: str, name: str) -> bool:
    if kind == "class":
        return bool(re.search(r"(?:^|[^\w-])\." + re.escape(name) + r"(?![\w-])", selector))
    # attribute selector: [data-reveal] / [data-reveal="1"] / [data-reveal~=...]
    return bool(re.search(r"\[\s*" + re.escape(name) + r"(?![\w-])", selector))


def _markup_uses_hidden_token(text: str, kind: str, name: str) -> bool:
    if kind == "class":
        class_values = re.findall(r"class\s*=\s*[\"']([^\"']*)[\"']", text)
        return any(name in value.split() for value in class_values)
    # attribute written inside a tag: <div class="x" data-reveal>
    return bool(re.search(r"<[^>]*\b" + re.escape(name) + r"(?![\w-])", text))


def _reveal_visibility_issues(base: str, css_text: str) -> list[str]:
    """Flag content hidden by default (opacity:0 / visibility:hidden) behind a
    reveal gating token (``.reveal`` class OR ``[data-reveal]`` attribute) that
    only a one-shot ``document.querySelectorAll`` on mount reveals.

    Observed failures:
      * a Vue site hid all sections with ``.reveal{opacity:0}`` and an App.vue
        mount hook queried ``.reveal`` before ``<router-view>`` rendered the page;
      * another used ``[data-reveal]{opacity:0}`` with ``nextTick(setupObserver)``
        — still before the async initial route mounted — so 25 blocks stayed
        invisible.
    """
    if not base or not os.path.isdir(base) or not css_text:
        return []
    if re.search(r"scripting\s*:\s*none", css_text, re.I):
        return []  # explicit no-JS fallback exists
    cleaned = _CSS_COMMENT_RE.sub("", css_text)
    hidden_tokens: list[tuple[str, str]] = []
    for kind, pattern in (("class", _CSS_CLASS_RULE_RE), ("attr", _CSS_ATTR_RULE_RE)):
        for match in pattern.finditer(cleaned):
            name, body = match.group(1), match.group(2)
            if (kind, name) in hidden_tokens:
                continue
            declarations = re.sub(r"\s+", " ", body).strip()
            if _HIDDEN_DECL_RE.search(" ; " + declarations + " ;"):
                hidden_tokens.append((kind, name))
    if not hidden_tokens:
        return []
    sources: dict[str, str] = {}
    scanned = 0
    for root, dirs, files in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in _REVEAL_SKIP_DIRS and not d.startswith("."))
        for filename in sorted(files):
            if not filename.lower().endswith(_REVEAL_SOURCE_EXTS):
                continue
            full = os.path.join(root, filename)
            try:
                if os.path.getsize(full) > 1_000_000:
                    continue
                with open(full, "r", encoding="utf-8", errors="ignore") as handle:
                    sources[os.path.relpath(full, base).replace("\\", "/")] = handle.read()
            except OSError:
                continue
            scanned += 1
            if scanned >= 300:
                break
        if scanned >= 300:
            break
    if not sources:
        return []
    router_present = any("<router-view" in text or "createRouter(" in text for text in sources.values())
    issues: list[str] = []
    for kind, hidden in hidden_tokens:
        query_file = query_line = ""
        for rel, text in sources.items():
            for match in _QUERY_SELECTOR_RE.finditer(text):
                selector = match.group(1)
                if _selector_uses_hidden_token(selector, kind, hidden):
                    query_file = rel
                    query_line = text.count("\n", 0, match.start()) + 1
                    break
            if query_file:
                break
        if not query_file:
            continue
        toggle = ""
        for match in re.finditer(r"classList\.(?:add|toggle)\(\s*['\"]([\w-]+)['\"]", sources.get(query_file, "")):
            toggle = match.group(1)
            break
        usage_files: list[str] = []
        for rel, text in sources.items():
            if rel == query_file:
                continue
            if _markup_uses_hidden_token(text, kind, hidden):
                usage_files.append(rel)
        if not usage_files:
            continue
        if len(usage_files) == 1 and not router_present and usage_files[0] == query_file:
            continue
        sample = ", ".join(usage_files[:3]) + (" …" if len(usage_files) > 3 else "")
        label = f"class '.{hidden}'" if kind == "class" else f"attribute '[{hidden}]'"
        usage = f".{hidden}" if kind == "class" else f"[{hidden}]"
        issues.append(
            f"hidden-by-default {label} (opacity:0/visibility:hidden) is only revealed via "
            f"a one-shot document.querySelector in {query_file}:{query_line}"
            + (f" (classList '{toggle}')" if toggle else "")
            + f"; {len(usage_files)} other source file(s) render {usage} ({sample})"
            + (" and the app renders routes asynchronously (<router-view>/createRouter)" if router_present else "")
            + ". Elements mounted after that query never become visible — do not hide content by default; "
            "if motion is needed animate transform only, or reveal per element after the route is ready (router.isReady())."
        )
    return issues


_BARE_FR_RE = re.compile(r"grid-template-columns\s*:\s*([^;}{]+)", re.IGNORECASE)


def _layout_antipattern_issues(css_blob: str) -> list[str]:
    """Static guards for the responsive overflow patterns seen in real deliveries."""
    issues: list[str] = []
    if not css_blob:
        return issues
    bare_grid = any(
        re.search(r"(?<![a-z])1fr\b", match.group(1), re.IGNORECASE)
        and "minmax(" not in match.group(1).lower()
        for match in _BARE_FR_RE.finditer(css_blob)
    )
    has_pre = bool(re.search(r"white-space\s*:\s*pre(?:\s*;|\s*})", css_blob, re.IGNORECASE))
    has_min_width_zero = bool(
        re.search(r"min-width\s*:\s*0(?:px|rem|em)?\s*(?:;|})", css_blob, re.IGNORECASE)
    )
    hides_overflow = bool(re.search(r"overflow-x\s*:\s*hidden", css_blob, re.IGNORECASE))
    if bare_grid and has_pre and not has_min_width_zero:
        issues.append(
            "layout overflow risk: grid-template-columns uses bare 1fr together with white-space:pre "
            "and no min-width:0; use repeat(2, minmax(0,1fr)) and set min-width:0; max-width:100% "
            "on grid children / code blocks, plus a single-column mobile breakpoint"
        )
    elif bare_grid and hides_overflow and not has_min_width_zero:
        issues.append(
            "layout overflow risk: bare 1fr grid + body overflow-x:hidden without min-width:0; "
            "overflow-x:hidden only hides the symptom - use minmax(0,1fr) and min-width:0 on children"
        )
    return issues


_CSS_RULE_RE = re.compile(r"([^{}]+)\{([^{}]*)\}", re.S)
_CSS_CLASS_RE = re.compile(r"\.([A-Za-z_][\w-]*)")


def _class_tokens_from_template(text: str) -> tuple[set[str], list[str]]:
    """Return (all class tokens used, root element classes) for a Vue/HTML file."""
    used: set[str] = set()
    root_classes: list[str] = []
    for match in re.finditer(r'(?:^|\s)class\s*=\s*["\']([^"\']*)["\']', text, re.I):
        for token in match.group(1).split():
            if re.match(r"^[A-Za-z_][\w-]*$", token):
                used.add(token)
    for match in re.finditer(r':class\s*=\s*"([^"]+)"', text, re.I):
        for token in re.findall(r"['\"]([A-Za-z_][\w-]*)['\"]", match.group(1)):
            used.add(token)
        for token in re.findall(r"\b([A-Za-z_][\w-]*)\b", match.group(1)):
            if token not in {"true", "false", "open", "active", "error", "hidden"}:
                used.add(token)
    template = re.search(r"<template[^>]*>(.*)</template>", text, re.S | re.I)
    if template:
        body = template.group(1)
        root = re.search(r"<\s*([A-Za-z][\w-]*)([^>]*)>", body)
        if root:
            attrs = root.group(2) or ""
            static = re.search(r'(?:^|\s)class\s*=\s*["\']([^"\']*)["\']', attrs, re.I)
            if static:
                root_classes = [token for token in static.group(1).split() if token]
            dynamic = re.search(r':class\s*=\s*"([^"]+)"', attrs, re.I)
            if dynamic:
                for token in re.findall(r"['\"]([A-Za-z_][\w-]*)['\"]", dynamic.group(1)):
                    if token not in root_classes:
                        root_classes.append(token)
    return used, root_classes


def _frontend_layout_issues(scan_root: str) -> list[str]:
    """Detect CSS/template layout wiring bugs in Vue/JSX frontend projects.

    A realtime delivery defined the 3-column layout on `.cockpit` in CSS but
    rendered the root element as `<div class="shell">`; every page check passed
    while the desktop layout collapsed into stacked full-width rows. This lint
    compares CSS layout classes against template class usage so that class
    contract mismatches become a CRITICAL must-fix item.
    """
    root = Path(scan_root)
    if not root.is_dir():
        return []
    vue_files: list[Path] = []
    css_text = ""
    for directory, dirs, files in os.walk(root):
        dirs[:] = [
            d for d in dirs
            if d not in {".git", "node_modules", "dist", "build", "__pycache__", ".venv", "venv", "public"}
            and not d.startswith(".")
        ]
        for name in files:
            full = Path(directory) / name
            lowered = name.lower()
            if lowered.endswith((".vue", ".jsx", ".tsx")):
                vue_files.append(full)
            elif lowered.endswith(".css"):
                try:
                    css_text += "\n" + full.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    pass
        if len(vue_files) > 200:
            break
    if not vue_files:
        return []
    used_classes: set[str] = set()
    root_classes: list[tuple[str, str]] = []
    for path in vue_files[:200]:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        used, roots = _class_tokens_from_template(text)
        used_classes.update(used)
        for token in roots:
            root_classes.append((path.name, token))
        for style in re.findall(r"<style[^>]*>(.*?)</style>", text, re.S | re.I):
            css_text += "\n" + style
    if not css_text.strip():
        return []
    css_classes: set[str] = set()
    layout_classes: set[str] = set()
    layout_name_re = re.compile(
        r"^(?:cockpit|app[-_]?shell|shell|layout|app[-_]?layout|workspace|dashboard|sidebar|side[-_]?panel|panel|main[-_]?layout)$",
        re.IGNORECASE,
    )
    for match in _CSS_RULE_RE.finditer(css_text):
        selector, body = match.group(1), match.group(2)
        if selector.strip().startswith("@"):
            continue
        classes = set(_CSS_CLASS_RE.findall(selector))
        if not classes:
            continue
        css_classes.update(classes)
        lowered_body = body.lower()
        is_layout = (
            re.search(r"display\s*:\s*(?:grid|flex)", lowered_body)
            or "grid-template" in lowered_body
            or re.search(r"flex-direction\s*:", lowered_body)
            or re.search(r"position\s*:\s*fixed", lowered_body)
            or re.search(r"height\s*:\s*100(?:vh|dvh)", lowered_body)
        )
        if is_layout:
            layout_classes.update(name for name in classes if layout_name_re.search(name))
    # Keep layout-critical classes that actually define the page shell/layout.
    unused_layout = sorted(
        name for name in layout_classes
        if name not in used_classes and name not in {"open", "active", "show", "hidden", "error", "loading"}
    )
    undefined_roots = [
        (file_name, token)
        for file_name, token in root_classes
        if token not in css_classes and re.search(r"shell|cockpit|layout|app|page|workspace|dashboard", token, re.I)
    ]
    issues: list[str] = []
    if unused_layout:
        displayed = ", ".join(f".{name}" for name in unused_layout[:4])
        if undefined_roots:
            file_name, token = undefined_roots[0]
            issues.append(
                f"CRITICAL layout class mismatch: CSS defines layout class(es) {displayed} but no template uses them; "
                f"{file_name} renders root class `.{token}` which has no CSS rule. Apply the defined layout class to "
                f"the root element (or rename the CSS selectors to `.{token}`) so the desktop grid/sidebar layout actually applies."
            )
        else:
            issues.append(
                f"CRITICAL layout class mismatch: CSS defines layout class(es) {displayed} but no template references them; "
                "wire the layout class onto the root/shell element so columns/sidebar rules apply."
            )
    elif undefined_roots and layout_classes:
        # Root class undefined while some layout CSS exists: likely the same rename bug.
        file_name, token = undefined_roots[0]
        sample = ", ".join(f".{name}" for name in sorted(layout_classes)[:3])
        issues.append(
            f"CRITICAL layout class mismatch: {file_name} root uses `.{token}` with no CSS rule while layout CSS "
            f"defines {sample}; align the root class name with the stylesheet."
        )
    return issues


def web_audit(ctx: ToolContext, args: dict[str, Any]) -> str:
    workspace = _workspace(ctx)
    base = workspace.resolve((args.get("path") or ".").strip() or ".")
    deploy_lines = _deploy_audit(base)
    skip = {".git", "node_modules", "dist", "build", "__pycache__", ".venv", "venv"}
    html_files, css_files = [], []
    if base.is_file():
        if base.suffix.lower() in (".html", ".htm"):
            html_files.append(base)
        # A single-file target (e.g. dist/index.html) still belongs to a project:
        # collect sibling stylesheets so design-system and visibility checks see them.
        parent = base.parent
        for root, dirs, files in os.walk(parent):
            dirs[:] = [d for d in dirs if d not in skip and not d.startswith(".")]
            for name in files:
                if name.lower().endswith(".css"):
                    css_files.append(os.path.join(root, name))
            if len(css_files) >= 40:
                break
    else:
        for root, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d not in skip and not d.startswith(".")]
            for name in files:
                full = os.path.join(root, name)
                lowered = name.lower()
                if lowered.endswith((".html", ".htm")):
                    html_files.append(full)
                elif lowered.endswith(".css"):
                    css_files.append(full)
            if len(html_files) >= 80:
                break
    html_files = sorted(html_files)[:80]
    css_files = sorted(css_files)[:40]
    if not html_files:
        header = f"[web_audit] no HTML files found under {base}"
        if deploy_lines:
            return header + "\ndeploy checks (FastAPI static hosting):\n" + "\n".join(deploy_lines)
        return header
    stray_files = []
    if base.is_dir():
        deliverable_exts = (".html", ".htm", ".css", ".js", ".json", ".md", ".svg", ".png",
                            ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".woff", ".woff2")
        for name in sorted(os.listdir(base)):
            full = os.path.join(base, name)
            if os.path.isfile(full) and not name.lower().endswith(deliverable_exts):
                stray_files.append(name)
    css_blob = ""
    for path in css_files:
        try:
            css_blob += open(path, "r", encoding="utf-8", errors="replace").read()
        except OSError:
            pass
    css_has_media = "@media" in css_blob
    css_has_vars = ":root" in css_blob and "--" in css_blob
    scan_root = base if base.is_dir() else base.parent
    issues = _reveal_visibility_issues(str(scan_root), css_blob)
    issues.extend(_layout_antipattern_issues(css_blob))
    frontend_issues = _frontend_layout_issues(str(scan_root))
    issues.extend(frontend_issues)
    pages = []
    shared_refs: dict[str, int] = {}
    total_inline = total_svg = total_table = 0
    for path in html_files:
        try:
            text = open(path, "r", encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        name = os.path.relpath(path, base)
        page_issues = []
        lowered = text.lower()
        if "<meta" not in lowered or "viewport" not in lowered:
            page_issues.append("missing viewport meta")
        if "<style" in lowered and "<link" not in lowered:
            page_issues.append("inline-only styles; use a shared stylesheet")
        for ref in re.findall(r'<link[^>]+href=["\']([^"\']+\.css[^"\']*)["\']', text, re.I):
            shared_refs[ref] = shared_refs.get(ref, 0) + 1
        inline = len(re.findall(r'style=["\']', text, re.I))
        total_inline += inline
        if inline > 20:
            page_issues.append(f"too many inline styles ({inline})")
        if not re.search(r"<(nav|header)\b", text, re.I):
            page_issues.append("missing nav/header")
        if len(re.findall(r"<h1\b", text, re.I)) != 1:
            page_issues.append("should contain exactly one <h1>")
        if not re.search(r"<(section|article|main)\b", text, re.I):
            page_issues.append("missing semantic sections")
        total_svg += len(re.findall(r"<svg\b", text, re.I))
        total_table += len(re.findall(r"<table\b", text, re.I))
        ids = re.findall(r'\bid=["\']([^"\']+)["\']', text)
        duplicates = sorted({item for item in ids if ids.count(item) > 1})
        if duplicates:
            page_issues.append("duplicate ids: " + ", ".join(duplicates[:6]))
        id_set = set(ids)
        anchors = re.findall(r'href=["\']#([^"\']+)["\']', text, re.I)
        broken_anchors = sorted({a for a in anchors if a not in id_set})
        if broken_anchors:
            page_issues.append("broken in-page anchors: " + ", ".join(broken_anchors[:8]))
        missing = []
        for ref in re.findall(r'(?:href|src)=["\']([^"\'#]+)["\']', text, re.I):
            if ref.lower().startswith(("http://", "https://", "//", "data:", "mailto:", "javascript:", "tel:")):
                continue
            target = os.path.normpath(os.path.join(os.path.dirname(path), ref.split("?")[0]))
            if not os.path.exists(target):
                missing.append(ref)
        if missing:
            page_issues.append("missing local assets: " + ", ".join(sorted(set(missing))[:6]))
        no_alt = [img for img in re.findall(r"<img\b[^>]*>", text, re.I) if "alt=" not in img.lower()]
        if no_alt:
            page_issues.append(f"{len(no_alt)} <img> missing alt")
        if os.name != "nt":
            try:
                mode = os.stat(path).st_mode & 0o777
                if mode & 0o444 != 0o444:
                    page_issues.append(
                        f"not world-readable (mode {oct(mode)[2:]}); nginx/web servers may return 403"
                    )
            except OSError:
                pass
        pages.append({"name": name, "issues": page_issues, "svg": 0, "table": 0, "inline": inline})
        issues.extend(f"{name}: {item}" for item in page_issues)
    if len(html_files) >= 2:
        if not css_files:
            issues.append("multi-page site has no CSS file; share assets/style.css")
        elif not css_has_media:
            issues.append("shared CSS has no @media responsive rules")
        if css_files and not css_has_vars:
            issues.append("shared CSS should define :root design tokens")
        if shared_refs and max(shared_refs.values()) < len(html_files):
            issues.append("not every page references the same shared CSS")
    required = args.get("required") or []
    if isinstance(required, str):
        required = [item for item in required.split(",") if item.strip()]
    if required:
        scan_root = base if base.is_dir() else base.parent
        blob_parts: list[str] = []
        scanned = 0
        content_exts = (".html", ".htm", ".css", ".js", ".mjs", ".cjs", ".ts", ".vue",
                        ".jsx", ".tsx", ".json")
        for scan_dir, dirs, files in os.walk(scan_root):
            dirs[:] = [d for d in dirs if d not in skip and not d.startswith(".")]
            for name in files:
                if not name.lower().endswith(content_exts):
                    continue
                full = os.path.join(scan_dir, name)
                try:
                    if os.path.getsize(full) > 2_000_000:
                        continue
                    with open(full, "r", encoding="utf-8", errors="ignore") as handle:
                        blob_parts.append(handle.read())
                except OSError:
                    continue
                scanned += 1
            if scanned >= 400:
                break
        haystack = "\n".join(blob_parts).lower()
        required_issues: list[str] = []
        for group in required:
            alternatives = [alt.strip().lower() for alt in str(group).split("/") if alt.strip()]
            if alternatives and not any(alt in haystack for alt in alternatives):
                required_issues.append(f"missing required content section: {group}")
        issues = required_issues + issues

    score = max(0, 100 - 6 * len(issues) - 2 * sum(len(page["issues"]) for page in pages))
    grade = "A (ship)" if score >= 85 else ("B (fix first)" if score >= 65 else "C (rework)")
    lines = [
        f"[web_audit] directory: {base}",
        f"pages {len(html_files)} / css {len(css_files)} / inline styles {total_inline} / svg {total_svg} / tables {total_table}",
        f"design system: shared CSS={'yes' if css_files else 'no'} @media={'yes' if css_has_media else 'no'} variables={'yes' if css_has_vars else 'no'}",
        f"score: {score}/100 - {grade}",
    ]
    if stray_files:
        lines.append(
            "note: non-deliverable files in output directory: "
            + ", ".join(stray_files[:10])
            + " (move helper scripts to a temp dir before delivery)"
        )
    if issues:
        lines.append("must fix:")
        lines += [f"  {index}. {item}" for index, item in enumerate(issues[:24])]
    else:
        lines.append("no structural design issues found.")
    if deploy_lines:
        lines.append("")
        lines.append("deploy checks (FastAPI static hosting):")
        lines += deploy_lines
    reference_path = str(args.get("reference") or "").strip()
    if reference_path:
        try:
            ref = workspace.resolve(reference_path)
            if ref.is_file():
                for target in html_files[:3]:
                    lines.append("")
                    lines.append(reference_analysis.compare(str(ref), target))
        except Exception as exc:
            lines.append(f"reference compare skipped: {type(exc).__name__}: {exc}")
    return _truncate("\n".join(lines), 8000)


async def ask_user(ctx: ToolContext, args: dict[str, Any]) -> str:
    question = str(args.get("question") or "").strip()
    if not question:
        raise ValueError("question is required")
    if ctx.call is None:
        raise RuntimeError("ask_user requires an active tool call")
    options = args.get("options") or []
    if not isinstance(options, list):
        options = []
    clean = [str(item).strip()[:200] for item in options if str(item).strip()][:6]
    ctx.call.arguments = {
        **args,
        "question": question[:2000],
        "options": clean,
        "context": str(args.get("context") or "")[:2000],
        "allow_free_text": args.get("allow_free_text", True) is not False,
    }
    manager = getattr(ctx.runtime, "manager", None)
    if manager is None or not hasattr(manager, "ask_question"):
        raise RuntimeError("interactive questions are unavailable in this runtime")
    return await manager.ask_question(ctx.session, ctx.call, ctx.run_id)


def task_placeholder(ctx: ToolContext, args: dict[str, Any]) -> str:
    # The runtime intercepts `task` before it reaches the registry and runs the
    # subagent loop there. This handler exists only so the tool spec is
    # registered and advertised to the model.
    return "task is handled by the runtime subagent dispatcher"


async def web_fetch(ctx: ToolContext, args: dict[str, Any]) -> str:
    if not WEB_FETCH_ENABLED:
        return "[web_fetch] disabled by configuration (HAOYUAN_WEB_FETCH=0)"
    url = str(args.get("url") or "").strip()
    if not url:
        raise ValueError("url is required")
    return await webfetch.fetch(url, args.get("max_chars") or None)


def reference_digest(ctx: ToolContext, args: dict[str, Any]) -> str:
    workspace = _workspace(ctx)
    path = workspace.resolve(args.get("path", ""))
    if not path.is_file():
        raise FileNotFoundError(f"reference not found: {args.get('path')}")
    return reference_analysis.digest(str(path), int(args.get("max_chars") or 9000))


def reference_compare(ctx: ToolContext, args: dict[str, Any]) -> str:
    workspace = _workspace(ctx)
    reference = workspace.resolve(args.get("reference", ""))
    target = workspace.resolve(args.get("target", ""))
    return reference_analysis.compare(str(reference), str(target))


def baseline_audit(ctx: ToolContext, args: dict[str, Any]) -> str:
    workspace = _workspace(ctx)
    path = workspace.resolve(args.get("path") or ".")
    return evidence_analysis.baseline_audit(
        str(path), int(args.get("max_chars") or 12000)
    )


def doc_consistency(ctx: ToolContext, args: dict[str, Any]) -> str:
    workspace = _workspace(ctx)
    path = workspace.resolve(args.get("path", ""))
    baseline = str(args.get("baseline") or "").strip()
    baseline_path = str(workspace.resolve(baseline)) if baseline else ""
    return evidence_analysis.doc_consistency(str(path), baseline_path)


async def describe_image(ctx: ToolContext, args: dict[str, Any]) -> Any:
    workspace = _workspace(ctx)
    path = workspace.resolve(args.get("path") or "")
    if not path.is_file():
        raise FileNotFoundError(f"image not found: {args.get('path')}")
    prompt = str(args.get("prompt") or "请描述这张图片的内容、布局和明显问题。")[:2000]
    mode = vision_analysis.vision_mode(ctx.session)
    if mode == "native":
        # The runtime attaches this image to the next model call; the main model
        # must have supports_vision=true.
        return vision_analysis.native_image_result(str(path), prompt)
    if mode == "sidecar":
        return await vision_analysis.describe_via_sidecar(
            str(path), prompt, int(args.get("max_tokens") or 800)
        )
    return (
        "[describe_image] 多模态能力未配置：当前主模型不支持视觉，也没有可用的 Qwen-VL sidecar。"
        "已按纯文本模式处理；可继续使用 web_audit / doc_consistency，或配置 "
        "ALIYUN_API_KEY / DASHSCOPE_API_KEY（或 aliyun 渠道的 qwen-vl 模型）。"
    )


def _find_browser() -> str | None:
    env_browser = os.getenv("HAOYUAN_BROWSER", "").strip()
    if env_browser and os.path.isfile(env_browser):
        return env_browser
    candidates: list[str] = []
    if os.name == "nt":
        for base in (os.getenv("PROGRAMFILES"), os.getenv("PROGRAMFILES(X86)"), os.getenv("LOCALAPPDATA")):
            if not base:
                continue
            candidates += [
                os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"),
                os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"),
            ]
    elif sys.platform == "darwin":
        candidates += [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        ]
    else:
        candidates += [
            "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
            "/usr/bin/microsoft-edge",
        ]
    for candidate in candidates:
        if os.path.isfile(candidate):
            return candidate
    for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge", "chrome", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    return None


async def web_screenshot(ctx: ToolContext, args: dict[str, Any]) -> str:
    workspace = _workspace(ctx)
    browser = _find_browser()
    if not browser:
        return (
            "[web_screenshot] no Chrome/Edge executable found. Install Chrome/Edge or set "
            "HAOYUAN_BROWSER to the browser executable."
        )
    url_arg = str(args.get("url") or "").strip()
    if url_arg:
        if not url_arg.lower().startswith(("http://", "https://", "file:///")):
            raise ValueError("url must start with http://, https:// or file:///")
        url = url_arg
        slug = re.sub(r"[^A-Za-z0-9._-]+", "-", url.split("://", 1)[-1])[:60].strip("-") or "page"
    else:
        raw_path = str(args.get("path") or "").strip()
        if not raw_path:
            raise ValueError("web_screenshot requires either path (workspace HTML file) or url")
        target = workspace.resolve(raw_path)
        if target.is_dir():
            target = target / "index.html"
        if not target.is_file():
            raise FileNotFoundError(f"file not found: {args.get('path')}")
        if target.suffix.lower() not in (".html", ".htm"):
            raise ValueError("web_screenshot only supports .html/.htm files")
        url = target.as_uri()
        slug = target.stem
    width = max(320, min(int(args.get("width") or 1440), 2560))
    height = max(240, min(int(args.get("height") or (6000 if args.get("full_page") else 900)), 20000))
    settle_ms = max(500, min(int(args.get("wait_ms") or 3000), 15000))
    # Keep the screenshot inside the workspace so describe_image can read it
    # through SafeWorkspace; the hidden folder is ignored by web_audit.
    out_dir = workspace.root / ".haoyuan" / "screenshots"
    out_dir.mkdir(parents=True, exist_ok=True)
    ignore = out_dir / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = out_dir / f"{slug}-{width}x{height}-{stamp}.png"
    with tempfile.TemporaryDirectory(prefix="haoyuan-shot-") as profile:
        command = [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--no-sandbox",
            # Let module scripts load from file:// and give the app time to mount:
            # without these two flags a Vite dist produced a blank 5.8 KB PNG.
            "--allow-file-access-from-files",
            "--disable-background-networking",
            f"--virtual-time-budget={settle_ms}",
            f"--user-data-dir={profile}",
            f"--window-size={width},{height}",
            f"--screenshot={out}",
            url,
        ]
        try:
            proc = await asyncio.to_thread(
                subprocess.run,
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
            )
        except subprocess.TimeoutExpired:
            return "[web_screenshot] browser timed out after 60s"
        if not out.is_file() or out.stat().st_size == 0:
            detail = (proc.stderr or proc.stdout or "").strip()[:800]
            return f"[web_screenshot] capture failed (exit {proc.returncode}): {detail}"
    # Text-readable DOM probe: a screenshot alone tells a text-only model nothing,
    # and a blank/partially-hidden page must be reported as a failure to fix.
    probe: dict[str, Any] = {}
    issues: list[str] = []
    advisories: list[str] = []
    viewport_widths: list[int] = []
    raw_viewports = args.get("viewports")
    if isinstance(raw_viewports, list):
        for item in raw_viewports:
            try:
                value = int(item)
            except (TypeError, ValueError):
                continue
            if value >= 240 and value not in viewport_widths:
                viewport_widths.append(value)
    if not viewport_widths:
        if args.get("full_page") or args.get("responsive") is False:
            viewport_widths = [width]
        else:
            viewport_widths = [width]
            for candidate in (1440, 1024, 768, 390):
                if candidate >= 240 and candidate not in viewport_widths:
                    viewport_widths.append(candidate)
    try:
        from tools import browser_probe

        probe = await browser_probe.inspect(
            browser,
            url,
            width=width,
            height=max(600, min(height, 1400)),
            wait_ms=min(settle_ms, 4000),
            timeout=60,
            viewports=viewport_widths,
        )
        issues = browser_probe.summarize_issues(probe)
        advisories = browser_probe.a11y_issues(probe)
    except Exception as exc:  # noqa: BLE001 - probe failure must not lose the screenshot
        probe = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200], "url": url}
    try:
        record = await ctx.runtime.storage.create_artifact(
            ctx.session_id, str(out), "screenshot", out.name, out.stat().st_size
        )
        if ctx.emit:
            await ctx.emit(ctx.session_id, "artifact.created", record, ctx.run_id)
        artifact_id = record.get("id")
    except Exception:
        artifact_id = None
    return json.dumps(
        {
            "ok": True,
            "path": str(out),
            "artifact_id": artifact_id,
            "url": url,
            "width": width,
            "height": height,
            "bytes": out.stat().st_size,
            "render_ok": not issues,
            "issues": issues,
            "advisories": advisories,
            "overflow_x": int(probe.get("overflow_x") or 0),
            "overflow_offenders": probe.get("overflow_offenders") or [],
            "layout_warnings": probe.get("layout_warnings") or [],
            "viewports": (
                (probe.get("layout") or {}).get("viewports")
                if isinstance(probe.get("layout"), dict)
                else probe.get("viewports")
            )
            or [],
            "render_check": probe,
            "note": (
                "Screenshot saved as an artifact. render_check is a headless-Chrome DOM probe after load+scroll "
                "across multiple viewports (default 1440/1024/768/390): require render_ok=true "
                "(hidden_text_blocks==0, no script/console errors, visible_chars>0, horizontal overflow_x<=1px) "
                "before claiming visual delivery; fix every issue."
            ),
        },
        ensure_ascii=False,
    )


async def web_smoke(ctx: ToolContext, args: dict[str, Any]) -> str:
    from tools import smoke

    url = str(args.get("url") or "").strip()
    if not url:
        raise ValueError("web_smoke requires url (the deployed app base URL)")
    try:
        timeout = float(args.get("timeout") or 8.0)
    except (TypeError, ValueError):
        timeout = 8.0
    report = await smoke.run_app_smoke(
        str(args.get("app_type") or "auto"),
        url,
        timeout=timeout,
        require_ws=args.get("require_ws") is not False,
    )
    return json.dumps(report, ensure_ascii=False)


def _unified(old: str, new: str, path: str, max_lines: int = 60) -> str:
    diff = list(
        difflib.unified_diff(
            old.splitlines(), new.splitlines(), fromfile=f"a/{path}", tofile=f"b/{path}", lineterm="", n=2
        )
    )
    if len(diff) > max_lines:
        diff = diff[:max_lines] + [f"... [diff truncated, {len(diff)} lines total]"]
    return "\n".join(diff)


def preview(name: str, workspace: str, args: dict[str, Any]) -> str:
    try:
        safe = SafeWorkspace(workspace)
        if name in ("edit_file", "write_file", "apply_patch"):
            rel = args.get("path", "")
            path = safe.resolve(rel)
            old = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
            new = old
            if name == "write_file":
                new = args.get("content", "")
                label = "overwrite" if old else "create"
            elif name == "apply_patch":
                new_src, error = _apply_unified_diff(old, args.get("patch") or "")
                if error:
                    return f"[patch] {rel}\n(patch cannot be applied: {error})"
                new = new_src or ""
                label = "patch"
            else:
                old_piece = args.get("old", "")
                new_piece = args.get("new", "")
                new = (
                    old.replace(old_piece, new_piece)
                    if args.get("replace_all")
                    else old.replace(old_piece, new_piece, 1)
                )
                label = "edit"
            if old == new:
                return f"[{label}] {rel}\n(no content change)"
            return f"[{label}] {rel}\n" + _unified(old, new, rel)
        if name == "multi_edit":
            parts = [preview("edit_file", workspace, edit) for edit in (args.get("edits") or [])]
            return "\n\n".join(parts) if parts else "(no edits)"
        if name == "delete_path":
            return f"[delete] {args.get('path')}" + (" (recursive)" if args.get("recursive") else "")
        if name == "move_path":
            return f"[move] {args.get('src')} -> {args.get('dst')}"
        if name == "run_shell":
            return f"[shell] {args.get('command', '')}"
        if name == "git":
            return f"[git] {args.get('action', '')} {args.get('args', '')}".strip()
        if name == "web_scaffold":
            return f"[web scaffold] {args.get('path', '.')}"
    except Exception as exc:
        return f"(preview failed: {type(exc).__name__}: {exc})"
    return ""


def _spec(name: str, description: str, properties: dict[str, Any], required: list[str] | None = None, **kwargs) -> ToolSpec:
    schema: dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return ToolSpec(name=name, description=description, input_schema=schema, **kwargs)


def tool_specs(source: str = "coding") -> list[ToolSpec]:
    return [
        _spec("read_file", "Read a text file in the workspace, optionally by line offset/limit.", {
            "path": {"type": "string"},
            "offset": {"type": "integer"},
            "limit": {"type": "integer"},
        }, ["path"], readonly=True, source=source),
        _spec("read_range", "Read a precise line range [start, end] (1-based, inclusive).", {
            "path": {"type": "string"},
            "start": {"type": "integer"},
            "end": {"type": "integer"},
        }, ["path", "start"], readonly=True, source=source),
        _spec("search_symbol", "Find function/class/method definitions by name (file:line + signature).", {
            "name": {"type": "string"},
            "kind": {"type": "string"},
            "limit": {"type": "integer"},
        }, ["name"], readonly=True, source=source),
        _spec("apply_patch", "Apply a minimal unified diff (or SEARCH/REPLACE blocks) to an existing file.", {
            "path": {"type": "string"},
            "patch": {"type": "string"},
        }, ["path", "patch"], risk="high", side_effect="write", confirm=True, readonly=False, source=source),
        _spec("write_file", "Create or fully overwrite a workspace file. Large files must be split: write a skeleton first, then append the rest with apply_patch/edit_file (<= 150 lines per call), because model output is length-capped.", {
            "path": {"type": "string"},
            "content": {"type": "string"},
        }, ["path", "content"], risk="high", side_effect="write", confirm=True, readonly=False, source=source),
        _spec("edit_file", "Replace a unique snippet in a file with a new snippet.", {
            "path": {"type": "string"},
            "old": {"type": "string"},
            "new": {"type": "string"},
            "replace_all": {"type": "boolean"},
        }, ["path", "old", "new"], risk="high", side_effect="write", confirm=True, readonly=False, source=source),
        _spec("multi_edit", "Atomically apply multiple snippet edits across files after validating all of them.", {
            "edits": {"type": "array", "items": {"type": "object"}},
        }, ["edits"], risk="high", side_effect="write", confirm=True, readonly=False, source=source),
        _spec("glob", "List workspace files matching a glob pattern such as src/**/*.vue.", {
            "pattern": {"type": "string"},
        }, ["pattern"], readonly=True, source=source),
        _spec("grep", "Regex search workspace contents. Returns file:line by default; pass content=true for text.", {
            "pattern": {"type": "string"},
            "include": {"type": "string"},
            "content": {"type": "boolean"},
        }, ["pattern"], readonly=True, source=source),
        _spec("list_dir", "List directories and files in a workspace directory.", {
            "path": {"type": "string"},
        }, source=source, readonly=True),
        _spec("project_scan", "Detect project structure, stack markers, and suggested build/test commands.", {}, source=source, readonly=True),
        _spec("run_shell", f"Run a shell command in the workspace (default 120s; dangerous commands blocked). Set timeout for legitimately slow commands such as git clone, downloads or builds (max {int(SHELL_TIMEOUT_MAX)}s). Set background=true for long builds/training/eval; it returns a job id immediately and notifies you when it finishes.", {
            "command": {"type": "string"},
            "timeout": {"type": "number", "description": f"Optional per-command timeout in seconds (default 120, max {int(SHELL_TIMEOUT_MAX)}). For background jobs, the job is killed after this limit; omit timeout for an unbounded background job."},
            "workdir": {"type": "string", "description": "Optional working directory inside the workspace."},
            "background": {"type": "boolean", "description": "Run in the background and return a job id immediately. Use the job tool to read output or stop it."},
        }, ["command"], risk="high", side_effect="write", confirm=True, readonly=False, timeout_s=150, source=source),
        _spec("run_shell_readonly", "Run a strictly read-only host inspection command, e.g. `which hermes`, `ls -la ~/.hermes`, `ps aux`, `systemctl status nginx`, `dpkg -l`. Use this to answer 'is X installed / running / listening?'. Shell operators (pipes, redirects, &&, ;) and any mutating command or flag are rejected; use run_shell when a change is actually required.", {
            "command": {"type": "string", "description": "A single simple read-only command (no pipes/redirects/chaining)."},
            "timeout": {"type": "number", "description": "Optional timeout in seconds (default 120)."},
        }, ["command"], risk="low", side_effect="none", confirm=False, readonly=True, timeout_s=90, source=source),
        _spec("job", "Manage background shell jobs started with run_shell(background=true): list jobs, read the tail of a job log, or stop a job.", {
            "action": {"type": "string", "enum": ["list", "output", "stop"], "description": "list, output, or stop"},
            "job_id": {"type": "string", "description": "Job id returned by run_shell(background=true)."},
            "max_chars": {"type": "integer", "description": "For action=output, max log characters to return (default 4000, max 20000)."},
        }, ["action"], risk="medium", side_effect="write", confirm=False, readonly=False, source=source),
        _spec("git", "Run a git read/write action (push is disabled).", {
            "action": {"type": "string"},
            "args": {"type": "string"},
        }, ["action"], risk="medium", side_effect="write", confirm=True, readonly=False, source=source),
        _spec("delete_path", "Delete a workspace file or directory.", {
            "path": {"type": "string"},
            "recursive": {"type": "boolean"},
        }, ["path"], risk="high", side_effect="irreversible", confirm=True, readonly=False, source=source),
        _spec("move_path", "Move or rename a workspace file/directory.", {
            "src": {"type": "string"},
            "dst": {"type": "string"},
        }, ["src", "dst"], risk="high", side_effect="write", confirm=True, readonly=False, source=source),
        _spec("web_scaffold", "Copy the built-in design system (style.css + app.js) into a web output directory.", {
            "path": {"type": "string"},
            "overwrite": {"type": "boolean"},
        }, risk="medium", side_effect="write", confirm=True, readonly=False, source=source),
        _spec("web_audit", "Static audit for multi-page HTML deliverables (responsive, links, a11y, consistency). Pass reference to also measure fidelity against a reference page. Pass required to verify that required content sections exist (synonym groups, e.g. ['价格/pricing/plan']).", {
            "path": {"type": "string"},
            "reference": {"type": "string"},
            "required": {"type": "array", "items": {"type": "string"}},
        }, readonly=True, source=source),
        _spec("reference_digest", "Extract the design system, structure, components and behaviors from a reference HTML/CSS/source file so a new deliverable can faithfully mirror it. Call this before building anything that says 'reference this page/file/style'.", {
            "path": {"type": "string"},
            "max_chars": {"type": "integer"},
        }, ["path"], readonly=True, source=source),
        _spec("reference_compare", "Check whether a generated page faithfully follows a reference page: palette, font stack, light/dark mode, breakpoints, and shared components.", {
            "reference": {"type": "string"},
            "target": {"type": "string"},
        }, ["reference", "target"], readonly=True, source=source),
        _spec("baseline_audit", "Extract measured facts (params, steps, minutes, CER, PESQ, F0, speakers, hours, licenses) from a prior project's README/MODEL_CARD/reports/data cards so a new plan can cite real baselines instead of guessing.", {
            "path": {"type": "string", "description": "Baseline project directory (or one report file)."},
            "max_chars": {"type": "integer", "description": "Output cap; default 12000."},
        }, ["path"], readonly=True, source=source),
        _spec("doc_consistency", "Check a plan/report HTML for cross-section contradictions (same entity with different numbers/attributes) and compare against a baseline directory when provided. Run before finishing any research deliverable.", {
            "path": {"type": "string", "description": "Generated plan/report HTML file."},
            "baseline": {"type": "string", "description": "Optional baseline project directory for data-card cross-checks."},
        }, ["path"], readonly=True, source=source),
        _spec("web_screenshot", "Capture a workspace HTML page or an http(s) URL with headless Chrome/Edge at a viewport (default 1440x900). Use height>=6000 or full_page for long reports. Saves a PNG artifact AND returns render_check (multi-viewport DOM probe after load+scroll: hidden_text_blocks, hidden_samples, script/console errors, visible_chars, sections, horizontal overflow_x + overflow_offenders at 1440/1024/768/390, a11y) so text-only models can detect blank/hidden content and responsive overflow.", {
            "path": {"type": "string", "description": "HTML file inside the workspace (or a directory containing index.html)."},
            "url": {"type": "string", "description": "Optional http(s)/file URL to capture instead of a workspace path (e.g. the deployed site)."},
            "width": {"type": "integer", "description": "Viewport width; default 1440."},
            "height": {"type": "integer", "description": "Viewport height; default 900, or 6000 with full_page."},
            "full_page": {"type": "boolean", "description": "Use a tall viewport for a full-report capture."},
            "viewports": {"type": "array", "items": {"type": "integer"}, "description": "Optional responsive widths for the layout probe; defaults to width + 1024/768/390 (single width when full_page)."},
            "responsive": {"type": "boolean", "description": "Set false to probe only the requested width."},
            "wait_ms": {"type": "integer", "description": "Settle time for scripts/animations before capture; default 3000."},
        }, [], readonly=True, source=source),
        _spec("web_smoke", "Run core happy-path smoke checks against a deployed app base URL: site (page + health), discussion (list, invalid input and not-found HTTP semantics via OpenAPI), realtime (health, WAV upload to /api/asr, WebSocket /ws/live hello). Returns JSON checks/issues; run it before claiming a running app is delivered.", {
            "url": {"type": "string", "description": "Deployed base URL, e.g. http://127.0.0.1:20668/."},
            "app_type": {"type": "string", "enum": ["auto", "site", "discussion", "realtime"], "description": "Application type; auto detects from OpenAPI paths."},
            "timeout": {"type": "number", "description": "Per-request timeout in seconds (default 8)."},
            "require_ws": {"type": "boolean", "description": "For realtime apps, require /ws/live hello handshake (default true)."},
        }, ["url"], readonly=True, timeout_s=45, source=source),
        _spec("describe_image", "Understand an image (screenshot/photo) with the hybrid vision path: if the main model supports vision, attach the image to the next model call (native); otherwise use the Qwen-VL sidecar and return text; if neither is configured, return a clear text-only notice.", {
            "path": {"type": "string", "description": "Image file inside the workspace (png/jpg/webp/gif)."},
            "prompt": {"type": "string", "description": "What to look for; default describes layout and visible problems."},
            "max_tokens": {"type": "integer", "description": "Sidecar output cap; default 800."},
        }, ["path"], readonly=True, source=source),
        _spec("ask_user", "Pause the running task and ask the user a blocking question. Call this instead of ending your turn whenever a decision, missing detail, or confirmation blocks safe progress. The task resumes in place with the user's answer.", {
            "question": {"type": "string", "description": "One clear, specific question."},
            "options": {"type": "array", "items": {"type": "string"}, "description": "Optional 2-4 short choices."},
            "allow_free_text": {"type": "boolean", "description": "Allow a typed answer in addition to the options."},
            "context": {"type": "string", "description": "Short context explaining why the answer matters."},
        }, ["question"], readonly=True, timeout_s=GATE_CONFIRM_TIMEOUT + 30, source=source),
        _spec("task", "Dispatch a read-only subagent with its own context. Set background=true to run it without blocking the current turn; its conclusion is injected automatically when it finishes.", {
            "description": {"type": "string"},
            "prompt": {"type": "string"},
            "readonly": {"type": "boolean"},
            "background": {"type": "boolean", "description": "Run the subagent in the background. Background subagents are always read-only."},
        }, ["description", "prompt"], readonly=True, subagent=True, source=source),
        _spec("web_fetch", "Fetch a public http(s) URL and return its readable text (HTML is stripped to text; JSON/plain/markdown pass through). Use it to verify external facts before citing them: licenses, model specs, dataset sizes, API docs. Private/loopback addresses are blocked. When a fetch fails, label the fact as unverified instead of guessing. If an API is rate-limited (HTTP 403/429 or Too many requests), do NOT retry the same URL or sleep; switch to an alternative source (for GitHub search use https://github.com/search?q=<query>&type=repositories) or answer from results already fetched.", {
            "url": {"type": "string", "description": "Absolute http:// or https:// URL."},
            "max_chars": {"type": "integer", "description": "Output cap; default 12000."},
        }, ["url"], readonly=True, timeout_s=WEB_FETCH_TIMEOUT + 15, source=source),
    ]


EXECUTORS = {
    "read_file": read_file,
    "read_range": read_range,
    "search_symbol": search_symbol,
    "apply_patch": apply_patch,
    "write_file": write_file,
    "edit_file": edit_file,
    "multi_edit": multi_edit,
    "glob": glob_files,
    "grep": grep_search,
    "list_dir": list_dir,
    "project_scan": project_scan,
    "run_shell": run_shell,
    "run_shell_readonly": run_shell_readonly,
    "job": job_tool,
    "git": git_tool,
    "delete_path": delete_path,
    "move_path": move_path,
    "web_scaffold": web_scaffold,
    "web_audit": web_audit,
    "reference_digest": reference_digest,
    "reference_compare": reference_compare,
    "baseline_audit": baseline_audit,
    "doc_consistency": doc_consistency,
    "web_screenshot": web_screenshot,
    "web_smoke": web_smoke,
    "describe_image": describe_image,
    "ask_user": ask_user,
    "task": task_placeholder,
    "web_fetch": web_fetch,
}


def register_dev_tools(registry, source: str = "coding") -> None:
    for spec in tool_specs(source):
        handler = EXECUTORS.get(spec.name)
        if handler is None:
            continue
        registry.register(spec, handler)
