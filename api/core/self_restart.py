from __future__ import annotations

"""Detect and defer restarts of the service that is running the agent.

An agent that runs ``systemctl restart haoyuan`` from inside its own task kills
the process that is executing it. The boot recovery then auto-resumes the run,
which repeats the restart, and the session appears to loop forever. Instead of
letting the command kill the live run, we record a restart request and let the
supervisor apply it once no session is active.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from configs.configs import DATA_DIR

_ACTIONS = (
    "restart",
    "try-restart",
    "reload-or-restart",
    "force-reload",
    "condrestart",
    "stop",
    "kill",
    "isolate",
)


def _request_path() -> Path:
    configured = os.getenv("HAOYUAN_RESTART_REQUEST_FILE", "").strip()
    if configured:
        return Path(configured).expanduser()
    return Path(DATA_DIR) / "restart.request.json"


def _cgroup_text() -> str:
    try:
        return Path("/proc/self/cgroup").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _cgroup_units() -> set[str]:
    units: set[str] = set()
    for token in re.split(r"[/\s]+", _cgroup_text()):
        unit = token.strip().lower()
        if unit.endswith(".service"):
            units.add(unit)
    return units


def _systemd_scope() -> str:
    """Return ``system``/``user`` when this process is actually systemd-managed."""
    text = _cgroup_text()
    if "user@" in text or "/user.slice/" in text:
        return "user"
    if os.environ.get("INVOCATION_ID") or _cgroup_units():
        return "system"
    return ""


def _service_aliases() -> set[str]:
    names: set[str] = set()
    candidates = [os.getenv("HAOYUAN_SERVICE_NAME", ""), "haoyuan.service", "haoyuan"]
    candidates.extend(sorted(_cgroup_units()))
    for raw in candidates:
        name = str(raw or "").strip().lower()
        if not name:
            continue
        names.add(name)
        if name.endswith(".service"):
            names.add(name[: -len(".service")])
    return names


def service_name() -> str:
    configured = os.getenv("HAOYUAN_SERVICE_NAME", "").strip()
    if configured:
        return configured
    units = sorted(_cgroup_units())
    if units:
        return units[0]
    return "haoyuan.service"


def _alias_alt() -> str:
    aliases = [name for name in _service_aliases() if name]
    aliases.sort(key=len, reverse=True)
    return "|".join(re.escape(alias) for alias in aliases)


def is_self_restart_command(command: str) -> bool:
    """True when a shell command would restart/stop the current HaoYuan service."""
    text = str(command or "")
    if not text.strip():
        return False
    lowered = text.lower()
    alias = _alias_alt()
    action = "|".join(re.escape(item) for item in _ACTIONS)
    if alias:
        alias_token = r"(?<![\w.-])(?:" + alias + r")(?![\w.-])"
        if re.search(
            rf"\bsystemctl\b[^\n;|&]*\b(?:{action})\b[^\n;|&]*{alias_token}",
            lowered,
        ):
            return True
        if re.search(
            rf"\bservice\s+{alias_token}\s+(?:{action})\b",
            lowered,
        ):
            return True
        if re.search(rf"\b(?:pkill|killall)\b[^\n;|&]*{alias_token}", lowered):
            return True
    if re.search(r"haoyuan_engine\.py\s+(?:stop|deploy)\b", lowered):
        return True
    if re.search(r"haoyuan_engine\.py\s+serve\b[^\n;|&]*--restart\b", lowered):
        return True
    if re.search(r"deploy[/\\](?:stop|restart|update)\.(?:sh|bat)\b", lowered):
        return True
    if re.search(r"\b(?:pkill|killall)\b[^\n;|&]*(?:main\.py|haoyuan_engine)", lowered):
        return True
    if re.search(r"\bkill\b[^\n;|&]*(?:\$\$|\$ppid|\$\(pgrep)", lowered):
        return True
    return False


def request_restart(
    *,
    session_id: str = "",
    command: str = "",
    reason: str = "",
) -> dict[str, Any]:
    """Persist a restart request applied by the supervisor once the host is idle."""
    payload: dict[str, Any] = {
        "requested_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "session_id": session_id,
        "command": command[:500],
        "reason": reason[:300],
        "service": service_name(),
    }
    path = _request_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, path)
    except OSError:
        pass
    return payload


def read_request() -> dict[str, Any] | None:
    try:
        data = json.loads(_request_path().read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def clear_request() -> None:
    try:
        _request_path().unlink()
    except OSError:
        pass


def _spawn(command: list[str]) -> bool:
    try:
        subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except OSError:
        return False


def spawn_restart(service: str = "") -> bool:
    """Restart the host service from a detached process.

    ``systemd-run --on-active`` creates a transient timer outside the service's
    cgroup, so the restart still fires even though shutting the service down
    would otherwise kill every child in that cgroup.
    """
    unit = (service or service_name()).strip() or "haoyuan.service"
    scope = _systemd_scope()
    if scope and Path("/run/systemd/system").exists() and shutil.which("systemctl"):
        user_flag = ["--user"] if scope == "user" else []
        runner = shutil.which("systemd-run")
        if runner:
            transient = f"haoyuan-agent-restart-{int(time.time())}"
            if _spawn(
                [
                    runner,
                    "--quiet",
                    "--collect",
                    "--on-active=2",
                    "--unit",
                    transient,
                    *user_flag,
                    "systemctl",
                    *user_flag,
                    "restart",
                    unit,
                ]
            ):
                return True
        if _spawn(["systemctl", *user_flag, "restart", unit]):
            return True
    engine = Path(__file__).resolve().parents[1] / "haoyuan_engine.py"
    if engine.is_file():
        return _spawn(
            [
                sys.executable,
                str(engine),
                "serve",
                "--restart",
                "--detach",
                "--no-open",
                "--data-dir",
                str(DATA_DIR),
            ]
        )
    return False
