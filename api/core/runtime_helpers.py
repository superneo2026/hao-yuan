"""Runtime helper functions extracted from ``core.runtime``.

Workspace classification, delivery ledger, task summaries and salvage helpers.
Public names are re-exported from ``core.runtime`` for existing callers/tests.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from configs.configs import TEXT_PREFIX_CHARS
from core import delivery as delivery_mod
from core.contracts import ToolCall
from core.intent import (
    _PATH_READ_TOOLS,
    _PROJECT_MARKER_FILES,
    estimate_complexity,
    is_casual_chat,
    is_information_request,
    is_question,
)
from core.links import truncate_preserving_url
from harness import deliverable as deliverable_check
from harness import repoindex

_CONTAINER_MARKER_FILES = (
    *_PROJECT_MARKER_FILES,
    "pyproject.toml",
    "requirements.txt",
    "setup.py",
    "setup.cfg",
    "go.mod",
    "Cargo.toml",
    "pom.xml",
    "composer.json",
)


def _workspace_is_container(workspace: str) -> bool:
    """True for a parent folder holding many unrelated projects (e.g. D:\\Env).

    Auto preloading a repo map/context pack from such a root walks unrelated
    trees and delayed the first model call by tens of seconds to minutes.
    """
    try:
        root = Path(workspace)
        if not root.is_dir():
            return False
        if any((root / name).is_file() for name in _CONTAINER_MARKER_FILES):
            return False
        if (root / "index.html").is_file():
            try:
                if sum(1 for _ in root.iterdir()) <= 20:
                    return False
            except OSError:
                return False
        entries = list(root.iterdir())
    except OSError:
        return False
    dirs = sum(1 for entry in entries if entry.is_dir())
    return len(entries) > 24 and dirs >= 4


def _preload_repo_context(workspace: str, query: str, max_chars: int) -> tuple[str, str]:
    idx = repoindex.get_index(workspace)
    try:
        repo_map_text = repoindex.repo_map(workspace, None, query, idx=idx)
    except Exception:
        repo_map_text = ""
    try:
        context_pack_text = repoindex.context_pack(workspace, query, max_chars, 18, idx=idx)
    except Exception:
        context_pack_text = ""
    return repo_map_text, context_pack_text


def _workspace_looks_like_project(workspace: str) -> bool:
    """True when the workspace itself is a project/deliverable rather than a broad directory."""
    try:
        root = Path(workspace)
    except (TypeError, ValueError):
        return False
    if not root.is_dir():
        return False
    if any((root / name).is_file() for name in _PROJECT_MARKER_FILES):
        return True
    if (root / "index.html").is_file():
        try:
            return sum(1 for _ in root.iterdir()) <= 20
        except OSError:
            return False
    return False


def output_target_ready(target: str, since: float) -> bool:
    if os.path.isdir(target):
        # Scratch files (the agent's own .tmp_*.py arithmetic helpers) must not
        # count as the deliverable; only real documents/files do.
        for path in deliverable_check.deliverable_files(target):
            try:
                if os.path.getmtime(path) >= since:
                    return True
            except OSError:
                continue
        return False
    if os.path.isfile(target):
        try:
            return os.path.getmtime(target) >= since
        except OSError:
            return False
    return False


def _tool_fingerprint(call: ToolCall) -> str:
    try:
        args = json.dumps(call.arguments, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        args = str(call.arguments)
    return f"{call.name}:{args}"


def _call_path(call: ToolCall) -> str:
    path = (call.arguments or {}).get("path")
    return str(path) if path else ""


def _normalize_path(path: str, workspace: str) -> str:
    try:
        full = path if os.path.isabs(path) else os.path.join(workspace or "", path)
        return os.path.normcase(os.path.normpath(full))
    except (TypeError, ValueError):
        return path


# Reads of the same path are counted per path, not per exact arguments.
def _path_fingerprint(call: ToolCall) -> str:
    if call.name in _PATH_READ_TOOLS:
        path = _call_path(call)
        if path:
            return f"{call.name}:{os.path.normcase(os.path.normpath(path))}"
    return ""


def announcement_prefix(text: str) -> str:
    """Normalized head of an assistant announcement, for repeat detection."""
    normalized = re.sub(r"\s+", " ", (text or "").strip()).lower()
    normalized = re.sub(r"[^\w\u4e00-\u9fff ]", "", normalized)
    return normalized[:TEXT_PREFIX_CHARS]


_SALVAGE_MIN_CHARS = 400


def _decode_partial_json_string(body: str) -> str:
    """Decode a JSON string literal that was cut off before its closing quote."""
    out: list[str] = []
    i = 0
    n = len(body)
    while i < n:
        ch = body[i]
        if ch == '"':
            break
        if ch == "\\":
            i += 1
            if i >= n:
                break
            esc = body[i]
            if esc == "n":
                out.append("\n")
            elif esc == "t":
                out.append("\t")
            elif esc == "r":
                out.append("\r")
            elif esc in ('"', "\\", "/"):
                out.append(esc)
            elif esc == "b":
                out.append("\b")
            elif esc == "f":
                out.append("\f")
            elif esc == "u" and i + 4 < n:
                try:
                    out.append(chr(int(body[i + 1 : i + 5], 16)))
                    i += 4
                except ValueError:
                    out.append(esc)
            else:
                out.append(esc)
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def salvage_truncated_write(name: str, raw: str) -> dict[str, Any] | None:
    """Recover path + complete-line prefix from a write_file call cut by the output limit.

    A single write_file of a full HTML page exceeded the provider's default
    8192-token ceiling; the JSON never closed and the whole generation was
    thrown away. Salvaging the prefix turns that waste into progress and gives
    the model an exact line to resume from.
    """
    if name != "write_file" or not raw:
        return None
    match = re.search(r'"path"\s*:\s*"((?:[^"\\]|\\.)*)"', raw)
    if not match:
        return None
    try:
        path = json.loads('"' + match.group(1) + '"')
    except ValueError:
        return None
    content = re.search(r'"content"\s*:\s*"', raw[match.end() :])
    if not content:
        return None
    text = _decode_partial_json_string(raw[match.end() + content.end() :])
    lines = text.split("\n")
    if len(lines) > 1:
        lines = lines[:-1]  # the last line is almost certainly cut mid-way
    complete = "\n".join(lines)
    if complete and not complete.endswith("\n"):
        complete += "\n"
    if len(complete) < _SALVAGE_MIN_CHARS:
        return None
    return {"path": path, "content": complete, "lines": complete.count("\n")}


def delivery_ledger(state: dict[str, Any]) -> str:
    """Harness-managed task state injected after every compaction.

    The LLM-written summary is prose and loses precise state; this block lists
    deliverable files, how far each got, and what remains, so the agent resumes
    without re-reading its own output.
    """
    lines: list[str] = []
    for target in state.get("output_targets") or []:
        files = deliverable_check.deliverable_files(target)
        if not files:
            lines.append(f"- MISSING {target}: not written yet")
            continue
        for path in files[:4]:
            try:
                size = os.path.getsize(path)
            except OSError:
                size = 0
            if path.lower().endswith(deliverable_check.HTML_EXTS):
                report = deliverable_check.html_report(path)
                lines.append(
                    f"- WRITTEN {path}: {size} bytes, {report.get('line_count', 0)} lines, "
                    f"{report.get('visible_chars', 0)} visible chars, "
                    f"{report.get('resolved_anchors', 0)}/{report.get('nav_anchors', 0)} nav anchors resolved, "
                    f"closed={report.get('closed', False)}"
                )
                if report.get("dead_anchors"):
                    listed = ", ".join(f"#{anchor}" for anchor in report["dead_anchors"][:12])
                    lines.append(f"    sections still missing (anchors without target): {listed}")
                if not report.get("closed"):
                    lines.append("    document is not closed: continue appending from the end of the file")
            else:
                lines.append(f"- WRITTEN {path}: {size} bytes")
    written = state.get("written_paths") or []
    if written:
        lines.append("- files written this run (oldest first): " + ", ".join(Path(p).name for p in written[-8:]))
    refs = state.get("reference_paths") or []
    if refs:
        lines.append("- reference files (already digested; do not re-read): " + ", ".join(Path(p).name for p in refs))
    lines.append(f"- step {state.get('total_steps', 0)}; next: write the missing sections / fix the listed issues, validate, finish")
    return "\n".join(lines)


def missing_deliverables(state: dict[str, Any]) -> list[str]:
    since = float(state.get("delivery_since") or 0.0)
    return [target for target in (state.get("output_targets") or []) if not output_target_ready(target, since)]


def _describe_deliverable(path: str, since: float) -> tuple[str, bool]:
    try:
        size = os.path.getsize(path)
    except OSError:
        size = 0
    try:
        fresh = os.path.getmtime(path) >= since if since else True
    except OSError:
        fresh = False
    if os.path.splitext(path)[1].lower() in deliverable_check.HTML_EXTS:
        report = deliverable_check.html_report(path)
        parts = [
            f"{size:,} B",
            f"{report.get('line_count', 0)} 行",
            f"{report.get('visible_chars', 0)} 可见字符",
            f"{report.get('resolved_anchors', 0)}/{report.get('nav_anchors', 0)} 锚点",
            "已闭合" if report.get("closed") else "未闭合",
        ]
        if report.get("dead_anchors"):
            parts.append("坏锚点 " + ", ".join(f"#{item}" for item in report["dead_anchors"][:5]))
        if report.get("broken_local_links"):
            parts.append("坏链接 " + ", ".join(report["broken_local_links"][:5]))
        return " · ".join(parts), fresh
    return f"{size:,} B", fresh


def task_summary_requested(session: dict[str, Any], state: dict[str, Any]) -> bool:
    """Only substantive tasks get a closing summary and delivery manifest.

    Simple Q&A, casual chat, explanations and read-only inspection finish with
    the model's normal reply; forcing a delivery summary there produces
    misleading "no deliverable file" / manifest noise for a one-line answer.
    This also applies when the prompt merely scores as "complex" (a path plus
    feature labels such as "一键构建并发版" inflate the complexity estimate) as
    long as the run did not write anything or ask for a deliverable.
    """
    state = state or {}
    if state.get("casual") and not state.get("output_targets") and not state.get("written_paths"):
        return False
    if state.get("output_targets") or state.get("written_paths"):
        return True
    if state.get("doc_mode"):
        return True
    try:
        plan = json.loads(session.get("plan") or "{}")
    except (ValueError, TypeError):
        plan = {}
    if isinstance(plan, dict) and plan.get("steps"):
        return True
    text = str(state.get("user_text") or session.get("first_question") or "").strip()
    # Read-only answer runs (chat, Q&A, explanation, inspection) never need a
    # delivery summary even when they used shell/read tools or scored "complex":
    # any tool call sets ``escalated`` (tool use detected), which must not turn
    # a read-only answer into a deliverable task.
    if not state.get("write_required"):
        if state.get("casual") or state.get("qa") or state.get("inspect"):
            return False
        if text and is_information_request(text):
            return False
    if state.get("escalated"):
        return True
    complexity = str(state.get("complexity") or "").strip().lower()
    if complexity:
        if complexity == "complex":
            return True
        if state.get("write_required") or state.get("shell_calls"):
            return True
        return complexity != "simple"
    if text and estimate_complexity(text) == "simple" and (is_casual_chat(text) or is_question(text)):
        return False
    return True


def task_summary_text(
    session: dict[str, Any],
    state: dict[str, Any],
    status: str,
    error: str = "",
    delivery: dict[str, Any] | None = None,
) -> str:
    """Deterministic closing summary shown even when the model never wrote one."""
    labels = {"done": "已完成", "error": "失败", "cancelled": "已取消"}
    lines = ["## 任务收尾总结", "", f"**状态**：{labels.get(status, status or '未知')}"]
    goal = re.sub(r"\s+", " ", str(session.get("first_question") or state.get("user_text") or "")).strip()
    if goal:
        lines.append(f"**目标**：{truncate_preserving_url(goal, 220)}")
    if state.get("started_at"):
        seconds = max(0, int(time.time() - float(state["started_at"])))
        suffix = f" · {state.get('total_steps')} 步" if state.get("total_steps") else ""
        lines.append(f"**用时**：{seconds}s{suffix}")
    elif session.get("elapsed_s"):
        lines.append(f"**用时**：{int(session['elapsed_s'])}s")

    since = float(state.get("delivery_since") or 0.0)
    targets = [str(item) for item in (state.get("output_targets") or []) if item]
    produced: list[str] = []
    produced_keys: set[str] = set()
    missing: list[str] = []
    for target in targets:
        if os.path.isdir(target):
            newest = deliverable_check.main_document(deliverable_check.deliverable_files(target))
            if newest:
                newest_path = newest[0]
                desc, fresh = _describe_deliverable(newest_path, since)
                if fresh:
                    produced.append(f"- `{newest_path}` — {desc}")
                    produced_keys.add(os.path.normcase(os.path.normpath(newest_path)))
                else:
                    missing.append(f"- `{target}` — 目录内没有本轮新生成的文件（最新：`{newest_path}`）")
            else:
                missing.append(f"- `{target}` — 目录为空或未生成文件")
        elif os.path.isfile(target):
            desc, fresh = _describe_deliverable(target, since)
            if fresh:
                produced.append(f"- `{target}` — {desc}")
                produced_keys.add(os.path.normcase(os.path.normpath(target)))
            else:
                missing.append(f"- `{target}` — 文件已存在，但不是本轮生成/修改的")
        else:
            missing.append(f"- `{target}` — 不存在或未生成")

    written: list[str] = []
    for item in (state.get("written_paths") or [])[-8:]:
        key = os.path.normcase(os.path.normpath(str(item)))
        if key in produced_keys or deliverable_check.is_temp_file(str(item)):
            continue
        try:
            size = os.path.getsize(item)
        except OSError:
            size = 0
        written.append(f"- `{item}` — {size:,} B")
        produced_keys.add(key)

    if produced:
        lines.append("**已生成**：")
        lines.extend(produced)
    if written:
        lines.append("**本轮写入**：")
        lines.extend(written)
    if missing:
        lines.append("**未完成**：")
        lines.extend(missing)
    if not produced and not written and not missing:
        lines.append("**产出**：本轮没有生成可交付文件。")

    delivery_block = delivery_mod.render_delivery_lines(delivery or state.get("delivery"))
    if delivery_block:
        lines.append("**交付与运行**：")
        lines.extend(delivery_block)
    manifest_path = str(state.get("manifest_path") or (delivery or {}).get("manifest_path") or "")
    if manifest_path:
        lines.append(f"**交付清单**：`{manifest_path}`")
    verification = state.get("verification")
    if isinstance(verification, dict) and verification:
        lines.append("**验证结果**：" + json.dumps(verification, ensure_ascii=False)[:600])
    unverified = state.get("unverified")
    if isinstance(unverified, list) and unverified:
        lines.append("**未验证项**：" + "；".join(str(item) for item in unverified[:6]))

    error = (error or str(session.get("error") or "")).strip()
    if error:
        lines.append(f"**原因**：{error[:600]}")
    if missing:
        lines.append(
            "**下一步**：请确认上面未完成的路径；如果该目录只是参考/输入目录，"
            "请在需求里注明“仅参考”，下一轮会跳过它。"
        )
    elif status == "error":
        lines.append("**下一步**：可以在本会话直接追加“继续”，或给出新的目标文件名；我会从现有产出继续，不重复已完成的工作。")
    else:
        lines.append("**下一步**：如需继续迭代，直接在本会话追加要求即可。")
    return "\n".join(lines)



def _workspace_diff(workspace: str, limit: int = 24000) -> str:
    if not workspace:
        return ""
    try:
        def git(*args: str, timeout: float = 10) -> str:
            return subprocess.run(
                ["git", "-C", workspace, *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            ).stdout

        parts = []
        root = git("rev-list", "--max-parents=0", "HEAD").strip().splitlines()
        if root:
            parts.append(git("diff", "--no-color", "--stat", root[0], "HEAD"))
            parts.append(git("diff", "--no-color", root[0], "HEAD", timeout=15))
        parts.append(git("diff", "--no-color", "HEAD", timeout=15))
        untracked = git("ls-files", "--others", "--exclude-standard")
        for relative in untracked.splitlines()[:20]:
            path = Path(workspace) / relative
            if not path.is_file() or path.stat().st_size > 200_000:
                continue
            try:
                content = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            parts.append(f"--- new file: {relative}\n{content[:4000]}")
        return "\n".join(part for part in parts if part.strip())[:limit]
    except Exception:
        return ""


def _plan_steps(session: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        plan = json.loads(session.get("plan") or "{}")
        return plan.get("steps") or []
    except (ValueError, TypeError):
        return []
