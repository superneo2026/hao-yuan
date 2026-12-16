"""Extract and verify explicit user requirements for delivery tasks.

The agent used to rely on a generic marketing-page checklist and its own
memory after context compaction. That caused two real regressions:

* a prompt asking for ``前端目录 web`` was delivered with ``src/`` at the
  project root;
* a realtime app forgot the prompt-mandated ``deploy-info.json`` record.

This module turns explicit requirements (folders, sections, content groups,
deployment records, ports) into a compact contract injected into the system
prompt and a deterministic pre-completion check.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

_FRONTEND_DIR_RE = re.compile(
    r"(?:前端目录|前端文件夹|前端路径|frontend\s+(?:dir|directory|folder)|front[-\s]?end\s+(?:dir|directory))"
    r"\s*(?:为|是|:|：)?\s*[`\"']?([A-Za-z0-9_][A-Za-z0-9_./\\-]{0,48})",
    re.IGNORECASE,
)
_SECTIONS_RE = re.compile(
    r"(?:内容完整|内容包含|包含内容|栏目|板块|sections?)\s*(?:[:：]|为|包含)\s*([^\n。]{2,240})",
    re.IGNORECASE,
)
_PORT_RANGE_RE = re.compile(r"(\d{4,5})\s*(?:[-~–—至到]|to)\s*(\d{4,5})")
_PATH_TEMPLATE_RE = re.compile(r"([A-Za-z]:[\\/][^\s，。；;]*\{[^}]+\}[^\s，。；;]*)")
_DATE_TOKEN_RE = re.compile(r"\{[^}]*(?:年|月|日|时间|日期|timestamp|date)[^}]*\}", re.IGNORECASE)

_CONTENT_GROUPS: list[tuple[str, list[str], list[str]]] = [
    (
        "competitors",
        ["竞品对标", "竞品对比", "竞品", "competitor", "compare"],
        ["竞品", "对比", "compare", "competitor"],
    ),
    (
        "updates",
        ["三端维护更新", "三端更新", "更新日志", "维护更新", "updates", "changelog"],
        ["更新", "updates", "changelog", "release"],
    ),
    (
        "discussion",
        ["讨论区", "论坛", "发帖", "讨论"],
        ["话题", "讨论", "topic", "post", "reply"],
    ),
    (
        "pricing",
        ["价格", "定价", "pricing", "套餐"],
        ["价格", "定价", "pricing", "套餐"],
    ),
]

_REALTIME_HINTS = ("实时对话", "实时语音", "语音对话", "声音", "realtime", "voice", "asr", "tts", "唤醒")
_DISCUSSION_HINTS = ("讨论区", "论坛", "community", "forum", "discussion")


def _clean_items(raw: str) -> list[str]:
    text = re.sub(r"^[\s\-*•]+", "", raw or "").strip()
    text = text.strip("。.;；")
    parts = re.split(r"[、,，;；|]+", text)
    items: list[str] = []
    for part in parts:
        item = part.strip().strip("`\"'“”").strip()
        if not item or len(item) > 48:
            continue
        if item.lower() in {"等", "etc", "and"}:
            continue
        if item not in items:
            items.append(item)
    return items


def _extract_port_range(text: str) -> list[int] | None:
    for match in _PORT_RANGE_RE.finditer(text or ""):
        try:
            low, high = int(match.group(1)), int(match.group(2))
        except ValueError:
            continue
        if 1024 <= low < high <= 65535 and high - low <= 50000:
            return [low, high]
    if "20000" in text and "60999" in text:
        return [20000, 60999]
    return None


def extract_requirements(text: str, workspace: str = "") -> dict[str, Any]:
    src = text or ""
    lowered = src.lower()
    frontend_dir = ""
    match = _FRONTEND_DIR_RE.search(src)
    if match:
        value = match.group(1).strip().strip("`\"'").replace("\\", "/").strip("/")
        if value and value.lower() not in {"vue3", "vue", "vite"} and "/" not in value[:1]:
            frontend_dir = value
    sections: list[str] = []
    for match in _SECTIONS_RE.finditer(src):
        for item in _clean_items(match.group(1)):
            if item not in sections:
                sections.append(item)
    # Only keep section lists with at least two meaningful entries.
    if len(sections) < 2:
        sections = []
    requires_deploy_info = (
        "deploy-info" in lowered or "deploy_info" in lowered or "部署信息" in src
    )
    port_range = _extract_port_range(src)
    is_realtime = any(hint in lowered for hint in _REALTIME_HINTS)
    is_discussion = any(hint in lowered for hint in _DISCUSSION_HINTS)
    content_groups: list[list[str]] = []
    if not is_realtime:
        for name, triggers, alternatives in _CONTENT_GROUPS:
            if name == "discussion" and not is_discussion:
                continue
            if name in {"competitors", "updates"} and not is_discussion:
                # Background lines ("三端维护更新 / 竞品对标") belong to the
                # discussion product context; site prompts list their own
                # visible sections explicitly and realtime apps are cockpits.
                continue
            if name == "pricing" and sections:
                continue
            if any(trigger in lowered for trigger in triggers):
                content_groups.append(alternatives)
    path_template = ""
    match = _PATH_TEMPLATE_RE.search(src)
    if match:
        path_template = match.group(1).strip()
    resolved_path_hint = ""
    if path_template:
        resolved_path_hint = _DATE_TOKEN_RE.sub(lambda m: _resolve_date_token(m.group(0)), path_template)
    constraints: list[str] = []
    if "白色" in src or "white background" in lowered:
        constraints.append("light/white background")
    if "纯静态" in src or "static only" in lowered or "无后端" in src:
        constraints.append("pure static / no backend")
    if "vue3" in lowered or "vue 3" in lowered:
        constraints.append("Vue3 frontend")
    if "只读" in src or "read-only" in lowered:
        constraints.append("product/reference repos are read-only; never modify them or stop their services")
    if "唯一端口" in src or "唯一性端口" in src or "unique port" in lowered:
        constraints.append("bind only 127.0.0.1 on a unique port in 20000-60999")
    return {
        "frontend_dir": frontend_dir,
        "sections": sections,
        "content_groups": content_groups,
        "requires_deploy_info": requires_deploy_info,
        "port_range": port_range or ([20000, 60999] if "20000" in src and "60999" in src else None),
        "path_template": path_template,
        "resolved_path_hint": resolved_path_hint,
        "constraints": constraints,
        "is_realtime": is_realtime,
        "is_discussion": is_discussion,
        "workspace": workspace,
    }


def _resolve_date_token(token: str) -> str:
    try:
        from datetime import datetime

        now = datetime.now()
        if "年" in token or "月" in token or "日" in token:
            if token.strip("{}") in ("年-月-日", "YYYY-MM-DD", "yyyy-MM-dd"):
                return now.strftime("%Y-%m-%d")
            return now.strftime("%Y-%m-%d")
        if "timestamp" in token.lower() or "时间" in token or "日期" in token:
            return "*"
        return "*"
    except Exception:
        return "*"


_SECTION_SYNONYMS: dict[str, str] = {
    "hero": "Hero/首屏/主标题/headline",
    "产品能力": "产品能力/能力/功能/feature/capability",
    "能力": "能力/功能/feature/capability",
    "三端体验": "三端/桌面端/Web端/终端/three",
    "产品实景": "实景/截图/showcase/screenshot/gallery",
    "性能数据": "性能/延迟/performance/benchmark",
    "竞品对比": "竞品/对比/compare/competitor",
    "快速开始": "快速开始/下载/quick start/download/install",
    "下载": "下载/download/install",
    "faq": "FAQ/常见问题",
    "页脚": "页脚/footer/联系/contact",
    "价格": "价格/定价/pricing/plan/套餐",
    "定价": "价格/定价/pricing/plan/套餐",
    "关于": "关于/about",
    "联系": "联系/contact/email/邮箱",
}


def section_requirements(sections: list[str], content_groups: list[list[str]] | None = None) -> list[str]:
    groups: list[str] = []
    for item in sections or []:
        key = str(item).strip()
        if not key:
            continue
        lowered = key.lower()
        mapped = _SECTION_SYNONYMS.get(lowered)
        if not mapped:
            for token, value in _SECTION_SYNONYMS.items():
                if token in lowered or lowered in token:
                    mapped = value
                    break
        group = mapped or key
        if group not in groups:
            groups.append(group)
    for alternatives in content_groups or []:
        group = "/".join(str(item) for item in alternatives if item)
        if group and group not in groups:
            groups.append(group)
    return groups


def render_contract(reqs: dict[str, Any]) -> str:
    if not isinstance(reqs, dict):
        return ""
    lines: list[str] = []
    frontend_dir = str(reqs.get("frontend_dir") or "").strip()
    if frontend_dir:
        lines.append(
            f"- Frontend directory is `{frontend_dir}`: put package.json, vite.config.*, index.html, "
            f"src/ and dist/ under `<project-root>/{frontend_dir}/` (never directly at the project root)."
        )
    sections = reqs.get("sections") or []
    if sections:
        lines.append("- Required visible page sections/content: " + "、".join(sections) + ".")
    groups = reqs.get("content_groups") or []
    if groups:
        readable = []
        for group in groups:
            if isinstance(group, list):
                readable.append(str(group[0]))
            else:
                readable.append(str(group))
        lines.append("- Required product content/features (from prompt context): " + "、".join(dict.fromkeys(readable)) + ".")
    if reqs.get("requires_deploy_info"):
        lines.append(
            "- Deployment record is mandatory: write `deploy-info.json` in the project root with "
            "url, host, port, pid, health_url, status, start_command, started_at; verify HTTP 200 + PID alive; "
            "keep the service running after verification."
        )
    port_range = reqs.get("port_range")
    if port_range:
        lines.append(f"- Server port must be a unique loopback port in {port_range[0]}-{port_range[1]} (127.0.0.1 only).")
    path_hint = str(reqs.get("resolved_path_hint") or "")
    if path_hint:
        lines.append(f"- Requested path template: `{path_hint}` (use one fixed unique root; keep all artifacts inside it).")
    constraints = reqs.get("constraints") or []
    if constraints:
        lines.append("- Other explicit constraints: " + "; ".join(str(item) for item in constraints) + ".")
    if not lines:
        return ""
    return (
        "\n\n# Hard requirements contract (extracted from the user's request; verify every item before finishing)\n"
        + "\n".join(lines)
        + "\nThis contract overrides generic skill defaults. Re-check it before calling any completion/summary step."
    )


def _is_drive_root(path: str) -> bool:
    try:
        full = os.path.abspath(path)
    except (TypeError, ValueError):
        return True
    return os.path.dirname(full) == full


def _is_within(path: str, base: str) -> bool:
    if not base:
        return True
    try:
        root = os.path.abspath(base)
        full = os.path.abspath(path)
        return os.path.normcase(os.path.commonpath([full, root])) == os.path.normcase(root)
    except (TypeError, ValueError):
        return False


def _project_markers(candidate: str) -> bool:
    return (
        os.path.isfile(os.path.join(candidate, "deploy-info.json"))
        or os.path.isfile(os.path.join(candidate, ".manifest.json"))
        or (os.path.isdir(os.path.join(candidate, "backend")) and os.path.isdir(os.path.join(candidate, "frontend")))
        or os.path.isfile(os.path.join(candidate, "requirements.txt"))
    )


def _workspace_output_markers(candidate: str) -> bool:
    return any(
        os.path.isfile(os.path.join(candidate, name))
        for name in ("deploy-info.json", "package.json", "index.html", "vite.config.js", "vite.config.mjs", "requirements.txt")
    )


def infer_project_roots(state: dict[str, Any], workspace: str) -> list[str]:
    """Best-effort project root(s) from explicit targets and written files."""
    roots: list[str] = []
    seen: set[str] = set()

    def add(path: str) -> None:
        try:
            full = os.path.abspath(path)
        except (TypeError, ValueError):
            return
        if _is_drive_root(full):
            # Never treat a filesystem/drive root as a project root.
            return
        key = os.path.normcase(full)
        if key in seen:
            return
        seen.add(key)
        roots.append(full)

    ws = ""
    if workspace:
        try:
            ws = os.path.abspath(workspace)
        except (TypeError, ValueError):
            ws = ""
    for item in state.get("output_targets") or []:
        text = str(item or "")
        if not text:
            continue
        try:
            path = text if os.path.isabs(text) else os.path.join(ws, text)
            base = path if os.path.isdir(path) else os.path.dirname(path)
        except (TypeError, ValueError):
            continue
        base = os.path.abspath(base)
        if ws:
            if os.path.normcase(base) == os.path.normcase(ws):
                continue
            if not _is_within(base, ws):
                # Deliverables live inside the session workspace; paths outside it
                # are read-only references (e.g. the product repo mentioned in a prompt).
                continue
        add(base)
    paths: list[str] = []
    for raw in state.get("written_paths") or []:
        text = str(raw or "")
        if not text:
            continue
        try:
            full = text if os.path.isabs(text) else os.path.join(ws, text)
            full = os.path.abspath(full)
        except (TypeError, ValueError):
            continue
        if ws and not _is_within(full, ws):
            continue
        paths.append(full)
    if paths:
        try:
            common = os.path.commonpath(paths)
            if os.path.normcase(common) == os.path.normcase(ws):
                # broad workspace: derive the top-level child folder(s)
                children = []
                for p in paths:
                    rel = os.path.relpath(p, ws)
                    first = rel.split(os.sep)[0]
                    if first and first != "..":
                        child = os.path.join(ws, first)
                        if child not in children:
                            children.append(child)
                if len(children) == 1:
                    add(children[0])
                elif ws and (
                    any(os.path.normcase(os.path.dirname(p)) == os.path.normcase(ws) for p in paths)
                    or _workspace_output_markers(ws)
                ):
                    add(ws)
            else:
                if os.path.isfile(common):
                    common = os.path.dirname(common)
                add(common)
        except ValueError:
            pass
    # For each inferred root, prefer an ancestor that looks like the project
    # root (contains deploy-info.json/.manifest.json or common project dirs).
    # Stay inside the workspace and never accept a bare drive root.
    final: list[str] = []
    for root in roots:
        original = root
        candidate = root
        promoted = False
        for _ in range(3):
            if _project_markers(candidate):
                promoted = True
                break
            parent = os.path.dirname(candidate)
            if not parent or parent == candidate:
                break
            if ws and not _is_within(parent, ws):
                break
            if ws and os.path.normcase(parent) == os.path.normcase(ws):
                if _project_markers(parent):
                    candidate = parent
                    promoted = True
                break
            candidate = parent
        if not promoted:
            candidate = original
        if _is_drive_root(candidate):
            candidate = original
        if not _is_drive_root(candidate) and candidate not in final:
            final.append(candidate)
    return final


def _frontend_texts(roots: list[str]) -> tuple[str, list[str]]:
    blob_parts: list[str] = []
    names: list[str] = []
    for root in roots:
        for base_name in ("web", "frontend", "src", "."):
            base = os.path.join(root, base_name)
            if not os.path.isdir(base):
                continue
            scanned = 0
            for directory, dirs, files in os.walk(base):
                dirs[:] = [
                    d for d in dirs
                    if d not in {"node_modules", "dist", "build", "__pycache__", ".venv", "venv", ".git", "seed", "data"}
                    and not d.startswith(".")
                ]
                for name in files:
                    lowered = name.lower()
                    if not lowered.endswith((".vue", ".js", ".jsx", ".ts", ".tsx", ".html", ".htm", ".svelte")):
                        continue
                    if lowered in {"main.js", "vite.config.js", "router.js"}:
                        pass
                    names.append(lowered)
                    try:
                        blob_parts.append((Path(directory) / name).read_text(encoding="utf-8", errors="ignore"))
                    except OSError:
                        continue
                    scanned += 1
                    if scanned >= 240:
                        break
                if scanned >= 240:
                    break
            if blob_parts:
                break
    return "\n".join(blob_parts), names


def feature_coverage_issues(reqs: dict[str, Any], roots: list[str]) -> list[str]:
    """Check that prompt-derived product features have a visible UI surface/path."""
    groups = reqs.get("content_groups") or []
    if not groups or not roots:
        return []
    blob, names = _frontend_texts(roots)
    if not blob:
        return []
    lowered = blob.lower()
    issues: list[str] = []
    for alternatives in groups:
        alts = [str(item).strip() for item in alternatives if str(item).strip()]
        if not alts:
            continue
        if alts and alts[0] in ("话题", "讨论", "topic", "post", "reply"):
            # Discussion itself is guaranteed by the app domain; no extra page check.
            continue
        strong = False
        for alt in alts:
            token = alt.lower()
            if any(token in name for name in names):
                strong = True
                break
            escaped = re.escape(token)
            patterns = (
                rf"<(?:h[1-6]|title|router-link|a|section|button)[^>]*>[^<]{{0,120}}{escaped}",
                rf"<(?:router-link|a|button)[^>]*>(?:\s|<[^>]+>)*[^<]{{0,80}}{escaped}",
                rf"(?:path|name|label|title|text|to|slug)\s*:\s*['\"][^'\"]*{escaped}",
                rf"id\s*=\s*['\"][^'\"]*{escaped}",
            )
            if any(re.search(pattern, blob, re.IGNORECASE) for pattern in patterns):
                strong = True
                break
        if not strong:
            issues.append(
                "required product content missing: the prompt context calls for "
                f"`{alts[0]}` content (e.g. a dedicated updates/competitor page, nav entry, route or visible section); "
                "add it to the frontend navigation/routes and backend data instead of mentioning it only in one hero sentence."
            )
    return issues


def requirement_issues(
    reqs: dict[str, Any],
    state: dict[str, Any],
    workspace: str,
    *,
    deploy_verified: bool | None = None,
    deploy_problems: list[str] | None = None,
) -> list[str]:
    """Deterministic pre-completion check for explicit requirements."""
    if not isinstance(reqs, dict) or not reqs:
        return []
    roots = infer_project_roots(state, workspace)
    if workspace and roots:
        scoped = [root for root in roots if _is_within(root, workspace)]
        roots = scoped or roots
    issues: list[str] = []
    frontend_dir = str(reqs.get("frontend_dir") or "").strip()
    if frontend_dir and roots:
        found = False
        for root in roots:
            target = os.path.join(root, *frontend_dir.replace("\\", "/").split("/"))
            if os.path.isdir(target):
                markers = ("package.json", "index.html", "vite.config.js", "vite.config.ts", "src")
                if any(os.path.exists(os.path.join(target, marker)) for marker in markers):
                    found = True
                    break
        if not found:
            sample = roots[0]
            issues.append(
                f"requirement mismatch: the user explicitly asked for frontend directory `{frontend_dir}`, "
                f"but no frontend project exists under `{os.path.join(sample, frontend_dir)}`; move the Vue/Vite "
                f"project files (package.json/vite.config/src/index.html/dist) into `{frontend_dir}/` and rebuild."
            )
    if reqs.get("requires_deploy_info"):
        if not roots:
            issues.append(
                "requirement mismatch: deploy-info.json is required by the task, but no project output root was detected; "
                "write deploy-info.json in the project root with url/host/port/pid/health_url/status/start_command."
            )
        else:
            existing = [os.path.join(root, "deploy-info.json") for root in roots if os.path.isfile(os.path.join(root, "deploy-info.json"))]
            if not existing:
                issues.append(
                    f"requirement mismatch: deploy-info.json is required by the task but missing in `{roots[0]}`; "
                    "write it with url, host, port, pid, health_url, status=running, start_command and keep the server running."
                )
            if existing:
                if deploy_problems:
                    issues.extend(f"deployment contract: {item}" for item in deploy_problems[:6])
                elif deploy_verified is False:
                    issues.append(
                        "deployment contract: deploy-info.json exists but its URL is not reachable (HTTP check failed); "
                        "start/restart the service and verify HTTP 200 + PID alive before finishing."
                    )
    if roots:
        issues.extend(feature_coverage_issues(reqs, roots))
    return issues


def validate_manifest_and_paths(reqs: dict[str, Any], state: dict[str, Any], workspace: str) -> list[str]:
    """Reserved for additional path-isolation checks (kept side-effect free)."""
    return []
