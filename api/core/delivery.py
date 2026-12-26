"""Unified delivery resolution: one source of truth for access URLs.

Delivery links used to be discovered in two incompatible places: shell command
regexes in ``outcome.collect_served_urls`` and a private deploy-info reader in
``runtime._render_audit_urls``. This module merges both, prefers the real
deploy record over throw-away preview servers (``python -m http.server`` used
during audits), probes the URL, and classifies deploy vs preview.

The public contract is intentionally plain JSON so the runtime, storage, SSE
events and the web DeliveryCard all render the same result.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

import httpx

from core import outcome as outcome_mod
from core.links import format_access_line, normalize_http_url

DEPLOY_INFO_NAMES = ("deploy-info.json",)
RUNTIME_NAMES = ("runtime.json",)
MANIFEST_NAMES = (".manifest.json", ".haoyuan-owner.json")

_PREVIEW_RE = re.compile(r"(?:-m\s+http\.server\b|\bhttp\.server\b|\bhttp-server\b|\bserve\s+dist\b)", re.IGNORECASE)
_PORT_IN_URL_RE = re.compile(r":(\d{2,5})(?:/|$)")


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def normalize_url(url: Any) -> str:
    text = str(url or "").strip()
    if not text:
        return ""
    if not text.lower().startswith(("http://", "https://")):
        return ""
    try:
        parsed = urlparse(text)
        if parsed.path in ("", "/"):
            text = text.rstrip("/") + "/"
    except ValueError:
        if not text.endswith("/"):
            text += "/"
    return text


def url_port(url: str) -> int | None:
    try:
        parsed = urlparse(url or "")
        if parsed.port:
            return int(parsed.port)
    except ValueError:
        pass
    match = _PORT_IN_URL_RE.search(url or "")
    if match:
        return outcome_mod._safe_port(match.group(1))
    return None


def _url_from_record(data: dict[str, Any]) -> str:
    for key in ("url", "deploy_url", "web_url", "http", "public_url"):
        url = normalize_url(data.get(key))
        if url:
            return url
    host = str(data.get("host") or "127.0.0.1").strip() or "127.0.0.1"
    for key in ("port", "web_port", "http_port", "api_port"):
        port = outcome_mod._safe_port(data.get(key))
        if port:
            return f"http://{host}:{port}/"
    return ""


def _safe_int(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _pid_alive(pid: int | None) -> bool | None:
    """Best-effort process liveness check that is safe on Windows."""
    if not pid:
        return None
    if os.name == "nt":
        try:
            import ctypes

            process_query_limited = 0x1000
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(process_query_limited, False, int(pid))
            if not handle:
                return False
            try:
                code = ctypes.c_ulong()
                ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
                return bool(ok and code.value == 259)
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return None
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False
    except Exception:
        return None


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        if not path.is_file() or path.stat().st_size > 512_000:
            return None
        # PowerShell ConvertTo-Json / Set-Content writes a UTF-8 BOM on Windows;
        # utf-8-sig accepts both BOM and plain UTF-8 JSON payloads.
        data = json.loads(path.read_text(encoding="utf-8-sig", errors="replace"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _candidate_dirs(targets: Iterable[str], workspace: str) -> list[str]:
    """Target dirs first, then their parents (bounded), then the workspace."""
    ordered: list[str] = []
    seen: set[str] = set()

    def add(path: str) -> None:
        try:
            full = os.path.abspath(path)
        except (TypeError, ValueError):
            return
        key = os.path.normcase(full)
        if key in seen:
            return
        seen.add(key)
        ordered.append(full)

    for raw in targets or []:
        text = str(raw or "").strip()
        if not text:
            continue
        try:
            path = Path(text)
            base = path if path.is_dir() else path.parent
        except (OSError, TypeError, ValueError):
            continue
        current = base
        for _ in range(4):
            add(str(current))
            parent = current.parent
            if parent == current:
                break
            current = parent
    if workspace:
        add(workspace)
        try:
            add(str(Path(workspace).parent))
        except (OSError, TypeError, ValueError):
            pass
    return ordered


def validate_deploy_info(data: dict[str, Any], url: str = "") -> list[str]:
    """Check the deploy-info delivery contract (ports, host, required fields)."""
    issues: list[str] = []
    if not isinstance(data, dict) or not data:
        return ["deploy-info.json is empty or not readable JSON"]
    resolved_url = url or _url_from_record(data)
    if not resolved_url:
        issues.append("deploy-info.json has no usable url/host+port")
    port = _safe_int(data.get("port")) or url_port(resolved_url)
    if port is None:
        issues.append("deploy-info.json is missing a numeric port")
    elif not (20000 <= port <= 60999):
        issues.append(f"port {port} is outside the required unique range 20000-60999")
    host = str(data.get("host") or "").strip().lower()
    if host and host not in ("127.0.0.1", "localhost", "::1"):
        issues.append(f"host {host!r} is not loopback 127.0.0.1")
    if not data.get("pid") and not data.get("process_id"):
        issues.append("deploy-info.json is missing pid")
    if not str(data.get("start_command") or data.get("command") or "").strip():
        issues.append("deploy-info.json is missing start_command")
    return issues


def _deploy_info_candidates(dirs: Iterable[str]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for folder in dirs:
        for name in DEPLOY_INFO_NAMES:
            path = Path(folder) / name
            data = _read_json(path)
            if not data:
                continue
            url = _url_from_record(data)
            if not url:
                continue
            found.append(
                {
                    "url": url,
                    "source": "deploy-info.json",
                    "file": str(path),
                    "preview": False,
                    "pid": _safe_int(data.get("pid") or data.get("process_id")),
                    "start_command": str(data.get("start_command") or data.get("command") or "").strip(),
                    "health_url": normalize_url(data.get("health_url")),
                    "declared_state": str(data.get("state") or data.get("status") or "").strip().lower(),
                    "declared_verified": data.get("verified"),
                    "contract_issues": validate_deploy_info(data, url),
                }
            )
    return found


def _runtime_candidates(dirs: Iterable[str]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for folder in dirs:
        for name in RUNTIME_NAMES:
            path = Path(folder) / name
            data = _read_json(path)
            if not data:
                continue
            url = _url_from_record(data)
            if not url:
                continue
            found.append(
                {
                    "url": url,
                    "source": "runtime.json",
                    "file": str(path),
                    "preview": False,
                    "pid": _safe_int(data.get("pid") or data.get("pid_web") or data.get("process_id")),
                    "start_command": str(data.get("start_command") or data.get("command") or "").strip(),
                    "health_url": normalize_url(data.get("health_url")),
                    "declared_state": str(data.get("state") or data.get("status") or "").strip().lower(),
                    "declared_verified": data.get("verified"),
                }
            )
    return found


def _manifest_candidates(dirs: Iterable[str]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for folder in dirs:
        for name in MANIFEST_NAMES:
            path = Path(folder) / name
            data = _read_json(path)
            if not data:
                continue
            access = data.get("access")
            url = ""
            pid = _safe_int(data.get("pid"))
            start_command = str(data.get("start_command") or "").strip()
            if isinstance(access, dict):
                url = normalize_url(access.get("deploy_url") or access.get("url"))
                pid = pid or _safe_int(access.get("pid"))
                start_command = start_command or str(access.get("start_command") or "").strip()
                served = access.get("served_urls")
            else:
                served = access if isinstance(access, list) else data.get("served_urls")
            if not url and isinstance(served, list):
                for item in served:
                    candidate = normalize_url(item)
                    if candidate:
                        url = candidate
                        break
            if not url:
                url = _url_from_record(data)
            if not url:
                continue
            found.append(
                {
                    "url": url,
                    "source": ".manifest.json",
                    "file": str(path),
                    "preview": False,
                    "pid": pid,
                    "start_command": start_command,
                    "health_url": normalize_url(data.get("health_url")),
                    "declared_state": str(data.get("state") or data.get("status") or "").strip().lower(),
                    "declared_verified": data.get("verified"),
                }
            )
    return found


def _shell_candidates(commands: Iterable[str]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for raw in commands or []:
        command = str(raw or "").strip()
        if not command:
            continue
        port = outcome_mod._port_from_command(command)
        if not port:
            continue
        found.append(
            {
                "url": f"http://127.0.0.1:{port}/",
                "source": "shell",
                "command": command[:300],
                "preview": bool(_PREVIEW_RE.search(command)),
                "pid": None,
                "start_command": command[:300],
                "health_url": "",
                "declared_state": "",
                "declared_verified": None,
            }
        )
    return found


def _probe(url: str, timeout: float) -> tuple[int, str]:
    try:
        with httpx.Client(timeout=timeout, trust_env=False, follow_redirects=True) as client:
            response = client.get(url)
            return int(response.status_code), ""
    except Exception as exc:  # noqa: BLE001 - probe failure is data, not an error
        return 0, f"{type(exc).__name__}: {exc}"[:160]


def _candidate_state(candidate: dict[str, Any], http_status: int, pid_alive: bool | None) -> tuple[bool, str]:
    declared = str(candidate.get("declared_state") or "").lower()
    verified = 200 <= http_status < 400
    if verified:
        return True, "running"
    if "stopped" in declared or "停止" in declared:
        return False, "stopped"
    if pid_alive is False:
        return False, "stopped"
    if http_status >= 400:
        return False, "unhealthy"
    if http_status == 0 and candidate.get("declared_verified") is True:
        return False, "unverified"
    return False, "unverified"


def resolve_delivery(
    commands: Iterable[str] | None = None,
    workspace: str = "",
    targets: Iterable[str] | None = None,
    *,
    probe: bool = True,
    probe_timeout: float = 0.6,
) -> dict[str, Any]:
    """Resolve the single delivery/access result for a finished run."""
    dirs = _candidate_dirs(targets or [], workspace)
    deploy_candidates = _deploy_info_candidates(dirs)
    runtime_candidates = _runtime_candidates(dirs)
    manifest_candidates = _manifest_candidates(dirs)
    shell_candidates = _shell_candidates(commands or [])

    ordered: list[dict[str, Any]] = []
    seen: set[str] = set()

    def push(items: Iterable[dict[str, Any]]) -> None:
        for item in items:
            url = normalize_url(item.get("url"))
            if not url or url in seen:
                continue
            item = {**item, "url": url}
            seen.add(url)
            ordered.append(item)

    push(deploy_candidates)
    push(runtime_candidates)
    push(manifest_candidates)
    push(shell_candidates)

    enriched: list[dict[str, Any]] = []
    for item in ordered:
        http_status = 0
        probe_error = ""
        if probe and not item.get("preview"):
            http_status, probe_error = _probe(item["url"], probe_timeout)
        elif probe and item.get("preview"):
            # Previews are checked too, but they never become the primary link
            # while a deploy-info/runtime record exists.
            http_status, probe_error = _probe(item["url"], min(probe_timeout, 0.4))
        pid_alive = _pid_alive(item.get("pid"))
        verified, state = _candidate_state(item, http_status, pid_alive)
        port = url_port(item["url"])
        public = {
            "url": item["url"],
            "source": item.get("source") or "",
            "preview": bool(item.get("preview")),
            "verified": bool(verified),
            "http_status": int(http_status),
            "state": state,
            "pid": item.get("pid"),
            "pid_alive": pid_alive,
            "port": port,
            "start_command": item.get("start_command") or item.get("command") or "",
            "health_url": item.get("health_url") or "",
        }
        if probe_error:
            public["probe_error"] = probe_error
        if item.get("file"):
            public["file"] = item["file"]
        if item.get("contract_issues"):
            public["contract_issues"] = list(item["contract_issues"])
        enriched.append(public)

    deploy_sources = {"deploy-info.json", "runtime.json", ".manifest.json"}
    deploy_entries = [item for item in enriched if item["source"] in deploy_sources and not item["preview"]]
    shell_deploy = [item for item in enriched if item["source"] == "shell" and not item["preview"]]
    preview_entries = [item for item in enriched if item["preview"]]

    primary: dict[str, Any] = {}
    if deploy_entries:
        primary = next((item for item in deploy_entries if item["verified"]), None) or deploy_entries[0]
    elif shell_deploy:
        primary = shell_deploy[0]

    deploy_url = primary.get("url") or ""
    primary_urls = {deploy_url} if deploy_url else set()
    previews = [item["url"] for item in preview_entries if item["url"] not in primary_urls]
    # Non-selected deploy candidates (e.g. a stale runtime.json alongside the
    # current deploy-info) are listed under "all" but never as previews.
    all_urls: list[str] = []
    for url in [deploy_url, *previews, *[item["url"] for item in enriched]]:
        if url and url not in all_urls:
            all_urls.append(url)

    access: dict[str, Any] = {
        "deploy_url": deploy_url,
        "verified": bool(primary.get("verified")),
        "http_status": int(primary.get("http_status") or 0),
        "state": primary.get("state") or ("none" if not all_urls else "unverified"),
        "pid": primary.get("pid"),
        "pid_alive": primary.get("pid_alive"),
        "port": primary.get("port"),
        "source": primary.get("source") or "",
        "start_command": primary.get("start_command") or "",
        "health_url": primary.get("health_url") or "",
        "previews": previews,
        "all": all_urls,
        "served_urls": all_urls,
    }
    if primary.get("file"):
        access["file"] = primary["file"]
    if primary.get("probe_error"):
        access["probe_error"] = primary["probe_error"]
    contract_issues = list(primary.get("contract_issues") or [])
    if contract_issues:
        access["contract_issues"] = contract_issues
    return {
        "generated_at": _now(),
        "access": access,
        "contract": {"ok": not contract_issues, "issues": contract_issues},
        "candidates": enriched[:16],
    }


def primary_links(delivery: dict[str, Any]) -> list[str]:
    """Links that belong in the user-facing final reply (previews last resort)."""
    if isinstance(delivery, dict) and delivery.get("deploy_expected") is False:
        return []
    access = (delivery or {}).get("access") or {}
    deploy_url = str(access.get("deploy_url") or "")
    if deploy_url:
        return [deploy_url]
    previews = access.get("previews") or []
    if previews:
        return [str(url) for url in previews[:3] if url]
    return []


_STATE_LABELS = {
    "running": "运行中",
    "stopped": "已停止",
    "unhealthy": "响应异常",
    "unverified": "未验证",
    "none": "未部署",
}


def render_delivery_lines(delivery: dict[str, Any] | None) -> list[str]:
    """Deterministic Markdown lines shared by the task summary and events."""
    if not isinstance(delivery, dict):
        return []
    if delivery.get("deploy_expected") is False:
        return []
    access = delivery.get("access") or {}
    if not isinstance(access, dict):
        return []
    lines: list[str] = []
    deploy_url = normalize_http_url(access.get("deploy_url") or "") or str(access.get("deploy_url") or "")
    state = str(access.get("state") or "")
    state_label = _STATE_LABELS.get(state, state or "未知")
    if deploy_url:
        parts = [state_label]
        http_status = access.get("http_status")
        if http_status:
            parts.append(f"HTTP {http_status}")
        if access.get("port"):
            parts.append(f"端口 {access.get('port')}")
        if access.get("pid"):
            parts.append(f"PID {access.get('pid')}")
        if access.get("source"):
            parts.append(f"来源 {access.get('source')}")
        lines.append(format_access_line(deploy_url, parts))
        if access.get("start_command") and state in {"stopped", "unhealthy", "unverified"}:
            lines.append(f"- **启动命令**：`{str(access.get('start_command'))[:240]}`")
        if access.get("verified") is False and state == "stopped":
            lines.append("- 说明：服务当前已停止；按上面的启动命令可恢复访问。")
    else:
        previews = [str(url) for url in (access.get("previews") or []) if url]
        if previews:
            safe_previews = [
                f"<{normalize_http_url(url)}>" if normalize_http_url(url) else url
                for url in previews[:4]
            ]
            lines.append(
                "- **访问链接**：未检测到带 deploy-info.json/runtime.json 的主部署链接；"
                "仅发现预览地址（非交付链接）：" + " / ".join(safe_previews)
            )
        else:
            lines.append("- **访问链接**：未检测到可验证的部署服务（无 deploy-info.json/runtime.json/服务端口）。")
    previews = [str(url) for url in (access.get("previews") or []) if url and url != deploy_url]
    if deploy_url and previews:
        safe_previews = [
            f"<{normalize_http_url(url)}>" if normalize_http_url(url) else url
            for url in previews[:4]
        ]
        lines.append("- **预览链接**（审计临时预览，不作为交付主链接）：" + " / ".join(safe_previews))
    contract_issues = access.get("contract_issues") or []
    if contract_issues:
        lines.append("- **部署契约告警**：" + "；".join(str(item) for item in contract_issues[:4]))
    return lines


def delivery_manifest_access(delivery: dict[str, Any] | None) -> dict[str, Any]:
    access = (delivery or {}).get("access") if isinstance(delivery, dict) else None
    if not isinstance(access, dict):
        return {"served_urls": []}
    return dict(access)
