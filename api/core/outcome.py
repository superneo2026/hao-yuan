"""Outcome helpers: loop-strategy detection, access-link discovery, and a
machine-readable delivery manifest.

These helpers are intentionally side-effect free (except ``write_manifest``) so
they can be unit-tested without booting the agent runtime. They back the
product optimizations documented as HY-01/02/03/04/10/15/16 in the review:

- HY-01/02: detect a package-install loop that never uses a project venv and
  suggest a concrete *strategy switch* instead of only stopping the run.
- HY-10: emit a machine-readable manifest (produced / missing / next steps).
- HY-15: surface the real access URL(s) the run started (so a completed site
  always ships its link).
- HY-16: never end a run "silently": a manifest always records the reason and
  the minimal next step, even when nothing was produced.
- HY-04: flag writes that landed outside the session workspace.
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any, Iterable

MANIFEST_SCHEMA = "haoyuan.manifest/v1"

_PIP_INSTALL_RE = re.compile(r"\b(?:pip3?|python3?\s+-m\s+pip)\s+install\b", re.IGNORECASE)
_VENV_RE = re.compile(
    r"(?:^|[\\/])\.?venv(?:[\\/]|$)|virtualenv|pipenv|poetry\s+run|conda\s+run",
    re.IGNORECASE,
)
_HTTP_SERVER_RE = re.compile(
    r"-m\s+http\.server\s+(?:--bind\s+\S+\s+|--directory\s+\S+\s+)?(?P<port>\d{2,5})",
    re.IGNORECASE,
)
_PORT_FLAG_RE = re.compile(r"(?:--port[=\s]+|-p\s+|PORT=(?P<envport>\d{2,5}))(?P<port>\d{2,5})", re.IGNORECASE)


def normalize_shell(command: str) -> str:
    """Normalize a shell command so semantically equal calls compare equal."""
    text = (command or "").strip().lower()
    text = text.replace("python3 -m pip", "pip").replace("python -m pip", "pip")
    text = text.replace('"', "").replace("'", "")
    return re.sub(r"\s+", " ", text)


def is_install_command(command: str) -> bool:
    return bool(_PIP_INSTALL_RE.search(command or ""))


_BUILD_CMD_RE = re.compile(
    r"\b(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?(?:build|install|ci)\b|"
    r"\b(?:vite|webpack|rollup|esbuild)\s+build\b|"
    r"\bcargo\s+(?:build|check)\b|\bgo\s+build\b|\bdotnet\s+(?:build|restore)\b|"
    r"\bmvn\b[^\n]*\b(?:package|install|compile)\b|\bgradlew?\b[^\n]*\b(?:build|assemble)\w*\b|"
    r"\bpython\d*\s+-m\s+(?:build|pip\s+install)\b|\bpip3?\s+install\b",
    re.IGNORECASE,
)


def is_build_command(command: str) -> bool:
    """Build/install commands that produce artifacts when they exit 0."""
    return bool(_BUILD_CMD_RE.search(command or ""))


def uses_venv(command: str) -> bool:
    return bool(_VENV_RE.search(command or ""))


def install_loop(commands: Iterable[str], window: int = 8) -> bool:
    """True when recent activity is repeated package installs with no venv.

    This is the signature of the observed 50-step failure: the model kept
    running ``pip install edge-tts`` against the system interpreter, failed,
    and retried the same intent. We only fire when at least two install
    commands appear and none of them isolate dependencies.
    """
    recent = [str(c) for c in list(commands)[-window:] if str(c).strip()]
    installs = [c for c in recent if is_install_command(c)]
    if len(installs) < 2:
        return False
    return not any(uses_venv(c) for c in installs)


def strategy_switch_hint(commands: Iterable[str], workspace: str = "") -> str:
    """A concrete 'change the approach' instruction injected once before stop."""
    cmds = [str(c) for c in list(commands) if str(c).strip()]
    last = cmds[-1] if cmds else "pip install ..."
    venv_py = os.path.join(workspace, ".venv", "Scripts", "python.exe") if workspace else ".venv/Scripts/python.exe"
    venv_py_posix = os.path.join(workspace, ".venv", "bin", "python") if workspace else ".venv/bin/python"
    return (
        "[system strategy switch] Your last steps keep failing on package installation; "
        "stopping now would ship nothing. Change strategy instead of retrying the same command:\n"
        f"1) Isolate deps in a project venv: `python -m venv .venv` then install with "
        f"`{venv_py} -m pip install ...` (Windows) or `{venv_py_posix} -m pip install ...` (POSIX).\n"
        "2) If the default index is slow/blocked, add a mirror: `-i https://pypi.tuna.tsinghua.edu.cn/simple`.\n"
        "3) If a heavy dependency (torch/funasr/onnxruntime) keeps failing, ship a minimal runnable "
        "loop first (text stream + cloud TTS/ASR or browser Web Speech) and note the optional heavy path.\n"
        f"Re-last command was: {last[:200]}"
    )


def _port_from_command(command: str) -> int | None:
    match = _HTTP_SERVER_RE.search(command)
    if match:
        return _safe_port(match.group("port"))
    if any(token in command.lower() for token in ("uvicorn", "vite", "http-server", "serve", "dev")):
        match = _PORT_FLAG_RE.search(command)
        if match:
            return _safe_port(match.group("port") or match.group("envport"))
    return None


def _safe_port(value: Any) -> int | None:
    try:
        port = int(value)
    except (TypeError, ValueError):
        return None
    return port if 1 <= port <= 65535 else None


def collect_served_urls(commands: Iterable[str], workspace: str = "") -> list[str]:
    """Discover local URLs the run started, from shell history and runtime.json."""
    urls: list[str] = []
    for command in commands or []:
        port = _port_from_command(str(command))
        if port:
            urls.append(f"http://127.0.0.1:{port}/")
    if workspace:
        urls.extend(_runtime_json_urls(workspace))
    seen: set[str] = set()
    ordered: list[str] = []
    for url in urls:
        if url not in seen:
            seen.add(url)
            ordered.append(url)
    return ordered


def _runtime_json_urls(workspace: str) -> list[str]:
    """Read a few conventional runtime.json files (cheap, bounded)."""
    candidates = [
        os.path.join(workspace, "runtime.json"),
        os.path.join(workspace, "backend", "runtime.json"),
        os.path.join(workspace, "deploy", "runtime.json"),
        os.path.join(workspace, "api", "data", "runtime.json"),
    ]
    urls: list[str] = []
    for path in candidates:
        try:
            if not os.path.isfile(path):
                continue
            with open(path, "r", encoding="utf-8", errors="ignore") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        for key in ("url", "web_url", "http"):
            value = data.get(key)
            if isinstance(value, str) and value.startswith("http"):
                urls.append(value.rstrip("/") + "/")
        for key in ("api_port", "port", "web_port", "http_port"):
            port = _safe_port(data.get(key))
            if port:
                urls.append(f"http://127.0.0.1:{port}/")
    return urls


def within_workspace(path: str, workspace: str) -> bool:
    if not workspace:
        return True
    try:
        target = os.path.realpath(path if os.path.isabs(path) else os.path.join(workspace, path))
        root = os.path.realpath(workspace)
        return os.path.commonpath([target, root]) == root
    except (ValueError, OSError):
        return True


def out_of_workspace_writes(paths: Iterable[str], workspace: str) -> list[str]:
    flagged: list[str] = []
    for path in paths or []:
        text = str(path)
        if not text:
            continue
        if not within_workspace(text, workspace):
            flagged.append(os.path.realpath(text if os.path.isabs(text) else os.path.join(workspace, text)))
    return flagged


def build_manifest(
    *,
    session_id: str,
    run_id: str,
    status: str,
    reason: str,
    steps: int,
    workspace: str,
    produced: Iterable[str],
    missing: Iterable[str],
    served_urls: Iterable[str],
    out_of_workspace: Iterable[str],
    shell_calls: Iterable[str],
    extra: dict[str, Any] | None = None,
    access: dict[str, Any] | None = None,
) -> dict[str, Any]:
    produced_list = [str(p) for p in produced]
    missing_list = [str(m) for m in missing]
    urls = [str(u) for u in served_urls]
    flagged = [str(p) for p in out_of_workspace]
    recent_calls = [str(c) for c in list(shell_calls)[-20:]]

    next_steps: list[str] = []
    if urls:
        next_steps.append("打开访问链接验收：" + " / ".join(urls[:3]))
    if missing_list:
        next_steps.append("补齐仍缺失的交付项：" + "、".join(missing_list[:5]))
    if install_loop(recent_calls):
        next_steps.append("改用项目 .venv 或镜像安装，避免系统 Python 反复失败")
    if flagged:
        next_steps.append("检查写到项目目录之外的文件，确认是否符合交付边界")
    if not next_steps:
        next_steps.append("回复“继续”沿用当前会话与检查点；已完成的文件不会被删除")

    manifest: dict[str, Any] = {
        "schema": MANIFEST_SCHEMA,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "session_id": session_id,
        "run_id": run_id,
        "status": status,
        "reason": reason,
        "steps": int(steps),
        "workspace": workspace,
        "produced": produced_list,
        "missing": missing_list,
        "access": {**(access or {}), "served_urls": urls},
        "out_of_workspace_writes": flagged,
        "install_loop": install_loop(recent_calls),
        "recent_shell_calls": recent_calls,
        "next_steps": next_steps,
    }
    if extra:
        manifest["extra"] = extra
    return manifest


def write_manifest(workspace: str, session_id: str, manifest: dict[str, Any]) -> str:
    """Persist the manifest under ``<workspace>/.haoyuan``. Returns path or ''."""
    if not workspace:
        return ""
    safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", session_id or "session")
    try:
        folder = os.path.join(workspace, ".haoyuan")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"manifest-{safe_id}.json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(manifest, handle, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return path
    except OSError:
        return ""


def summary_lines(manifest: dict[str, Any]) -> list[str]:
    """Human-readable lines appended to the task summary for HY-15/HY-10."""
    lines: list[str] = []
    urls = (manifest.get("access") or {}).get("served_urls") or []
    if urls:
        lines.append("- 访问链接：")
        lines.extend(f"  - {url}" for url in urls[:8])
    flagged = manifest.get("out_of_workspace_writes") or []
    if flagged:
        lines.append(f"- 注意：{len(flagged)} 个产出写在项目目录之外（详见清单）")
    path = manifest.get("manifest_path")
    if path:
        lines.append(f"- 交付清单：`{path}`")
        lines.append("- 说明：清单为机器可读 manifest（产出/缺失/访问链接/下一步）。")
    return lines
