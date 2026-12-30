#!/usr/bin/env python3
"""HaoYuan unified engine runtime.

Every distribution shell (npm CLI, source scripts, desktop, VS Code) talks to
this module instead of re-implementing environment setup, port allocation,
health checks, process lifecycle, data directories and upgrade hand-off.

The module intentionally uses only the Python standard library so it can
bootstrap the virtualenv before FastAPI is available.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from configs.paths import configured_data_dir, default_user_data_dir, ensure_data_config

API_DIR = Path(__file__).resolve().parent
ROOT = API_DIR.parent
WEB_DIR = ROOT / "web"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8030
PORT_TRIES = 100
READY_PREFIX = "HAOYUAN_READY "
MIN_NODE_MAJOR = 18
IS_WINDOWS = os.name == "nt"
JSON_MODE = False


class EngineError(RuntimeError):
    """A user-facing runtime failure."""


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _log(message: str) -> None:
    stream = sys.stderr if JSON_MODE else sys.stdout
    print(f"[HaoYuan] {message}", file=stream, flush=True)


def _warn(message: str) -> None:
    print(f"[HaoYuan] {message}", file=sys.stderr, flush=True)


def package_version() -> str:
    try:
        data = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
        version = str(data.get("version") or "").strip()
        if version:
            return version
    except (OSError, ValueError):
        pass
    return os.getenv("HAOYUAN_VERSION", "").strip() or "0.0.0"


def _version_key(value: str) -> tuple[int, ...]:
    numbers = [int(part) for part in re.findall(r"\d+", value or "")]
    while len(numbers) < 4:
        numbers.append(0)
    return tuple(numbers[:4])


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.replace(temp, path)
    except OSError:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        try:
            temp.unlink()
        except OSError:
            pass
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _run(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    capture: bool = False,
    check: bool = False,
    timeout: float | None = None,
    label: str = "",
) -> subprocess.CompletedProcess:
    if label:
        _log(label)
    try:
        result = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            env=env,
            stdout=subprocess.PIPE if capture else None,
            stderr=subprocess.PIPE if capture else None,
            text=True,
            timeout=timeout,
        )
    except FileNotFoundError as exc:
        raise EngineError(f"找不到命令: {cmd[0]}（{exc}）") from exc
    except subprocess.TimeoutExpired as exc:
        raise EngineError(f"命令超时: {' '.join(cmd)}") from exc
    if check and result.returncode != 0:
        detail = ""
        if capture:
            detail = (result.stderr or result.stdout or "").strip()
        raise EngineError(f"命令失败（退出码 {result.returncode}）: {' '.join(cmd)}" + (f"\n{detail}" if detail else ""))
    return result


def _venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if IS_WINDOWS else "bin/python")


CORE_IMPORT_MODULES = (
    "fastapi",
    "uvicorn",
    "websockets",
    "aiosqlite",
    "httpx",
    "pydantic",
    "multipart",
    "jieba",
    "pypdf",
    "docx",
)
PIP_CONSTRAINT_VARS = {"PIP_CONSTRAINT", "PIP_BUILD_CONSTRAINT"}
PIP_CONFLICT_PATTERN = re.compile(
    r"ResolutionImpossible|conflicting dependencies|Cannot install .+ because|"
    r"has requirement .+ but you have|No matching distribution found for setuptools",
    re.IGNORECASE,
)


def _deps_ok(python: Path) -> bool:
    modules = CORE_IMPORT_MODULES + (("winpty",) if IS_WINDOWS else ())
    check = "; ".join(f"import {name}" for name in modules)
    try:
        result = subprocess.run(
            [str(python), "-c", check],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _pip_constraint_vars(env: dict[str, str] | None = None) -> list[str]:
    source = os.environ if env is None else env
    return sorted(key for key in source if key.upper() in PIP_CONSTRAINT_VARS)


def _pip_env() -> dict[str, str]:
    env = os.environ.copy()
    for key in list(env):
        if key.upper() in PIP_CONSTRAINT_VARS:
            env.pop(key, None)
    return env


def _pip_run(cmd: list[str], env: dict[str, str]) -> tuple[int, str]:
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=env,
        )
    except FileNotFoundError as exc:
        raise EngineError(f"找不到命令: {cmd[0]}（{exc}）") from exc
    tail: list[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
        tail.append(line)
        if len(tail) > 200:
            del tail[:100]
    return proc.wait(), "".join(tail)


def _pip_args() -> list[str]:
    args = ["-m", "pip", "install"]
    index = os.getenv("HAOYUAN_PIP_INDEX_URL", "").strip()
    if index:
        args.extend(["--index-url", index])
    return args


def _pip_install(python: Path, args: list[str], *, label: str, attempts: int = 3) -> None:
    """Install with retries; mirrors often return one-off IncompleteRead errors."""
    base = [
        str(python),
        *_pip_args(),
        "--disable-pip-version-check",
        "--timeout",
        "120",
        "--retries",
        "5",
    ]
    env = _pip_env()
    removed = _pip_constraint_vars()
    if removed:
        _warn(f"检测到全局 pip 约束（{', '.join(removed)}），安装豪源依赖时已忽略。")
    last_code = 0
    last_output = ""
    for attempt in range(1, max(1, attempts) + 1):
        cmd = list(base)
        if attempt > 1:
            cmd.append("--no-cache-dir")
        cmd.extend(args)
        _log(f"{label}（第 {attempt}/{attempts} 次）")
        last_code, last_output = _pip_run(cmd, env)
        if last_code == 0:
            return
        if PIP_CONFLICT_PATTERN.search(last_output or ""):
            _warn("检测到确定性依赖冲突，跳过剩余重试。")
            break
        if attempt < attempts:
            time.sleep(attempt * 2)
    hint = "请检查网络或 HAOYUAN_PIP_INDEX_URL。"
    if PIP_CONFLICT_PATTERN.search(last_output or ""):
        hint = "依赖版本冲突（已自动忽略全局 PIP_CONSTRAINT），请检查 requirements 或镜像源。"
    raise EngineError(f"{label}失败（pip 退出码 {last_code}）。{hint}")


def _ensure_runtime(args: argparse.Namespace, *, install: bool = True) -> tuple[Path, dict[str, Any]]:
    if args.python:
        python = Path(args.python).expanduser().resolve()
        if not python.is_file():
            raise EngineError(f"指定的 Python 不存在: {python}")
        if not _deps_ok(python):
            raise EngineError(f"指定的 Python 缺少依赖: {python}")
        return python, {"mode": "external", "venv": None}

    if args.bundled or os.getenv("HAOYUAN_EMBEDDED", "").strip().lower() in {"1", "true", "yes"}:
        python = Path(sys.executable)
        if not _deps_ok(python):
            raise EngineError(
                "嵌入式运行时缺少依赖。请确认 engine 包已预装 requirements.txt，"
                "或改用 --venv 指定虚拟环境。"
            )
        return python, {"mode": "bundled", "venv": None}

    if sys.prefix != sys.base_prefix and _deps_ok(Path(sys.executable)):
        return Path(sys.executable), {"mode": "active-venv", "venv": sys.prefix}

    venv = _default_venv(args)
    python = _venv_python(venv)
    if python.is_file() and _deps_ok(python):
        return python, {"mode": "venv", "venv": str(venv)}

    if not install:
        raise EngineError(f"运行时未就绪: {venv}")

    _log(f"创建 Python 虚拟环境: {venv}")
    if venv != (API_DIR / "env1").resolve():
        _log(f"安装目录不可写，改用用户目录存放虚拟环境: {venv}")
    venv.parent.mkdir(parents=True, exist_ok=True)
    _run([sys.executable, "-m", "venv", str(venv)], check=True)

    _run(
        [str(python), *_pip_args(), "--upgrade", "pip"],
        env=_pip_env(),
        capture=False,
        check=False,
        label="升级 pip ...",
    )
    try:
        _pip_install(python, ["-r", str(API_DIR / "requirements.txt")], label="安装后端依赖")
    except EngineError:
        # A broken mirror should not make the client unusable if the system
        # interpreter already has the runtime dependencies.
        if _deps_ok(Path(sys.executable)):
            _warn("venv 依赖安装失败，回退到系统 Python（已具备后端依赖）。")
            return Path(sys.executable), {"mode": "system-fallback", "venv": str(venv)}
        raise
    if not _deps_ok(python):
        if _deps_ok(Path(sys.executable)):
            _warn("venv 依赖仍不完整，回退到系统 Python（已具备后端依赖）。")
            return Path(sys.executable), {"mode": "system-fallback", "venv": str(venv)}
        raise EngineError("后端依赖安装后仍无法导入 fastapi/uvicorn/aiosqlite。")
    return python, {"mode": "venv", "venv": str(venv)}


def _resolve_web_dist() -> Path:
    return Path(os.getenv("HAOYUAN_WEB_DIST_DIR", WEB_DIR / "dist")).expanduser().resolve()


def _web_dist_stale(dist: Path) -> bool:
    """True when frontend sources are newer than the built ``dist``.

    ``web/dist`` is git-ignored, so a source checkout that was updated without
    rebuilding would keep serving the previous UI. Comparing mtimes makes
    ``start.*`` and ``deploy`` pick up the latest frontend automatically.
    """
    index = dist / "index.html"
    try:
        dist_mtime = index.stat().st_mtime
    except OSError:
        return True
    sources: list[Path] = [
        WEB_DIR / "index.html",
        WEB_DIR / "package.json",
        WEB_DIR / "package-lock.json",
        WEB_DIR / "vite.config.js",
    ]
    for sub in ("src", "public"):
        base = WEB_DIR / sub
        if not base.is_dir():
            continue
        try:
            sources.extend(path for path in base.rglob("*") if path.is_file())
        except OSError:
            pass
    for path in sources:
        try:
            if path.is_file() and path.stat().st_mtime > dist_mtime:
                return True
        except OSError:
            continue
    return False


def _npm_command() -> str | None:
    for name in ("npm.cmd", "npm"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _node_version() -> tuple[int, str, str]:
    node = shutil.which("node") or shutil.which("node.exe")
    if not node:
        return 0, "", ""
    try:
        result = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return 0, "", node
    raw = (result.stdout or result.stderr or "").strip()
    match = re.match(r"v?(\d+)\.", raw)
    major = int(match.group(1)) if match else 0
    if result.returncode != 0:
        return 0, raw, node
    return major, raw, node


def _node_check() -> tuple[bool, str]:
    major, raw, node = _node_version()
    if not node:
        return False, "未找到 node（需要 Node.js 18+；macOS 可用 nvm 或 brew install node）"
    if not raw:
        return False, f"无法读取 Node.js 版本（{node}）"
    if major < MIN_NODE_MAJOR:
        return (
            False,
            f"当前 {raw}，需要 Node.js {MIN_NODE_MAJOR}+（macOS 可用 nvm install 18 或 brew install node）",
        )
    return True, f"{raw} ({node})"


def _npm_global_prefix() -> tuple[str, bool]:
    npm = _npm_command()
    if not npm:
        return "", False
    try:
        result = subprocess.run([npm, "prefix", "-g"], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return "", False
    prefix = (result.stdout or "").strip()
    if result.returncode != 0 or not prefix:
        return prefix, False
    path = Path(prefix)
    probe = path if path.exists() else path.parent
    try:
        writable = probe.exists() and os.access(probe, os.W_OK)
    except OSError:
        writable = False
    return prefix, writable


def _can_write_dir(target: Path) -> bool:
    try:
        if target.exists():
            return target.is_dir() and os.access(target, os.W_OK)
        parent = target.parent
        parent.mkdir(parents=True, exist_ok=True)
        return os.access(parent, os.W_OK)
    except OSError:
        return False


def _default_venv(args: argparse.Namespace) -> Path:
    explicit = getattr(args, "venv", None) or os.getenv("HAOYUAN_VENV")
    if explicit:
        return Path(explicit).expanduser().resolve()
    package_venv = (API_DIR / "env1").resolve()
    if _can_write_dir(package_venv):
        return package_venv
    # Global npm installs (e.g. /usr/local/lib/node_modules on macOS) are often
    # owned by root. Keep the virtualenv in the user data dir instead of failing
    # with EACCES when creating or updating api/env1.
    return (_resolve_data_dir(args) / "venv").resolve()


def _node_modules_stale(web_dir: Path) -> bool:
    """True when ``node_modules`` is missing or older than the lock files."""
    modules = web_dir / "node_modules"
    if not modules.is_dir():
        return True
    try:
        stamp = (modules / ".package-lock.json").stat().st_mtime
    except OSError:
        return True
    for name in ("package.json", "package-lock.json"):
        try:
            manifest = web_dir / name
            if manifest.is_file() and manifest.stat().st_mtime > stamp:
                return True
        except OSError:
            continue
    return False


def _npm_install(npm: str) -> None:
    npm_args = [npm, "install", "--no-audit", "--no-fund"]
    registry = os.getenv("HAOYUAN_NPM_REGISTRY", "").strip()
    if registry:
        npm_args.extend(["--registry", registry])
    _run(npm_args, cwd=WEB_DIR, check=True, label="安装前端依赖 ...")


def _ensure_web(args: argparse.Namespace) -> Path:
    dist = _resolve_web_dist()
    if (
        (dist / "index.html").is_file()
        and not getattr(args, "rebuild_web", False)
        and not _web_dist_stale(dist)
    ):
        return dist
    if getattr(args, "no_build_web", False):
        if (dist / "index.html").is_file():
            return dist
        raise EngineError("缺少 web/dist，且已指定 --no-build-web。")
    if not WEB_DIR.is_dir():
        raise EngineError(f"找不到前端目录: {WEB_DIR}")

    npm = _npm_command()
    if not npm:
        if (dist / "index.html").is_file():
            _warn("未找到 npm，继续使用现有的 web/dist。")
            return dist
        raise EngineError("未找到 npm，无法构建前端。请安装 Node.js 18+。")

    node_major, node_raw, node_path = _node_version()
    if node_path and node_raw and node_major < MIN_NODE_MAJOR:
        raise EngineError(
            f"Node.js 版本过低：当前 {node_raw}，需要 Node.js {MIN_NODE_MAJOR}+。"
            "请升级 Node.js（macOS 可用 nvm install 18 或 brew install node）后重试。"
        )

    vite = WEB_DIR / "node_modules" / "vite" / "package.json"
    installed = False
    if not vite.is_file() or _node_modules_stale(WEB_DIR):
        _npm_install(npm)
        installed = True

    result = _run([npm, "run", "build"], cwd=WEB_DIR, check=False, label="构建前端 ...")
    if result.returncode != 0 and not installed:
        # A half-finished or outdated node_modules often shows up as unresolved
        # imports during build; reinstall once and retry before falling back.
        _warn("前端构建失败，重新安装前端依赖后重试 ...")
        _npm_install(npm)
        installed = True
        result = _run([npm, "run", "build"], cwd=WEB_DIR, check=False, label="构建前端 ...")
    if result.returncode != 0:
        if (dist / "index.html").is_file():
            _warn("前端构建失败，继续使用现有的 web/dist。")
            return dist
        raise EngineError("前端构建失败。")
    if not (dist / "index.html").is_file():
        raise EngineError(f"前端构建完成但缺少入口文件: {dist / 'index.html'}")
    return dist


def _user_data_dir() -> Path:
    return default_user_data_dir()


def _resolve_data_dir(args: argparse.Namespace) -> Path:
    if getattr(args, "data_dir", None):
        return Path(args.data_dir).expanduser().resolve()
    env_dir = os.getenv("HAOYUAN_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    configured = configured_data_dir(_resolve_config(args))
    if configured:
        return Path(configured).expanduser().resolve()
    return _user_data_dir()


def _resolve_runtime_file(args: argparse.Namespace, data_dir: Path) -> Path:
    if getattr(args, "runtime_file", None):
        return Path(args.runtime_file).expanduser().resolve()
    if getattr(args, "data_dir", None):
        # An explicit --data-dir always defines an isolated instance. Derive the
        # runtime file from it instead of honoring an inherited HAOYUAN_RUNTIME_FILE:
        # tools launched from a running engine inherit that variable, so without
        # this guard `serve --data-dir <tmp>` would attach to (and could stop) the
        # parent instance instead of starting its own.
        return (data_dir / "runtime.json").resolve()
    env_file = os.getenv("HAOYUAN_RUNTIME_FILE", "").strip()
    if env_file:
        return Path(env_file).expanduser().resolve()
    return (data_dir / "runtime.json").resolve()


def _resolve_config(args: argparse.Namespace) -> Path:
    if getattr(args, "config", None):
        return Path(args.config).expanduser().resolve()
    env_file = os.getenv("HAOYUAN_CONFIG", "").strip()
    if env_file:
        return Path(env_file).expanduser().resolve()
    return (Path.home() / ".config" / "haoyuan" / "config.json").resolve()


def _ensure_shared_data_config(args: argparse.Namespace, data_dir: Path) -> None:
    if getattr(args, "data_dir", None) or os.getenv("HAOYUAN_DATA_DIR", "").strip():
        return
    ensure_data_config(data_dir, config_file=_resolve_config(args))


def _port_in_use(host: str, port: int) -> bool:
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if IS_WINDOWS:
            exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
            if exclusive is not None:
                probe.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        else:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind((host or DEFAULT_HOST, int(port)))
        return False
    except OSError:
        return True
    finally:
        probe.close()


def _find_free_port(host: str, base: int, *, strict: bool = False) -> int:
    if base == 0:
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            probe.bind((host or DEFAULT_HOST, 0))
            return int(probe.getsockname()[1])
        finally:
            probe.close()
    if strict and _port_in_use(host, base):
        raise EngineError(f"端口 {base} 已被占用。")
    for port in range(int(base), int(base) + PORT_TRIES):
        if not _port_in_use(host, port):
            return port
    if strict:
        raise EngineError(f"端口 {base} 已被占用。")
    raise EngineError(f"在 {base} 附近找不到空闲端口。")


def _health_host(host: str) -> str:
    return "127.0.0.1" if host in {"0.0.0.0", "::", ""} else host


def _is_healthy(host: str, port: int, timeout: float = 2.0) -> bool:
    if not port:
        return False
    url = f"http://{_health_host(host)}:{port}/api/health"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return 200 <= response.status < 300
    except (OSError, urllib.error.URLError):
        return False


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if IS_WINDOWS:
        try:
            result = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            return str(pid) in (result.stdout or "")
        except (OSError, subprocess.TimeoutExpired):
            return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return True
    closing = stat.rfind(")")
    fields = stat[closing + 2 :].split() if closing >= 0 else []
    if fields and fields[0] in {"Z", "X"}:
        return False
    return True


def _pid_cmdline(pid: int) -> str:
    if pid <= 0:
        return ""
    if IS_WINDOWS:
        try:
            result = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    f"(Get-CimInstance Win32_Process -Filter \"ProcessId={pid}\").CommandLine",
                ],
                capture_output=True,
                text=True,
                timeout=8,
            )
            return (result.stdout or "").strip()
        except (OSError, subprocess.TimeoutExpired):
            return ""
    proc_cmdline = Path(f"/proc/{pid}/cmdline")
    try:
        if proc_cmdline.exists():
            raw = proc_cmdline.read_bytes()
            return raw.replace(b"\x00", b" ").decode("utf-8", "replace").strip()
    except OSError:
        pass
    try:
        result = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="],
            capture_output=True,
            text=True,
            timeout=8,
        )
        return (result.stdout or "").strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _pid_is_engine(pid: int) -> bool | None:
    """Best-effort check that ``pid`` is a HaoYuan engine process.

    Returns ``None`` when the platform cannot expose the command line (callers
    should then treat a live PID as the lock owner to stay conservative).
    """
    cmdline = _pid_cmdline(pid).lower()
    if not cmdline:
        return None
    return "haoyuan_engine" in cmdline


def _lock_owner_status(path: Path) -> str:
    """Return ``absent`` / ``live`` / ``stale`` for an engine lock file."""
    if not path.exists():
        return "absent"
    try:
        pid = int(path.read_text(encoding="utf-8").strip() or "0")
    except (OSError, ValueError):
        return "stale"
    if pid <= 0 or not _pid_alive(pid):
        return "stale"
    # A live PID that is clearly not a HaoYuan engine is a reused PID: the
    # lock is stale and must be reclaimed, otherwise startup blocks forever.
    if _pid_is_engine(pid) is False:
        return "stale"
    return "live"


def _acquire_lock(path: Path) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(3):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.write(fd, str(os.getpid()).encode("ascii"))
            os.close(fd)
            return True
        except FileExistsError:
            if _lock_owner_status(path) == "live":
                return False
            try:
                path.unlink()
            except OSError:
                pass
    return False


def _release_lock(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _lock_is_held(path: Path) -> bool:
    return _lock_owner_status(path) == "live"


def _lock_owner_pid(path: Path) -> int:
    try:
        return int(path.read_text(encoding="utf-8").strip() or "0")
    except (OSError, ValueError):
        return 0


def _kill_pid(pid: int, *, force: bool = True, tree: bool = False) -> None:
    if pid <= 0 or pid == os.getpid():
        return
    if IS_WINDOWS:
        cmd = ["taskkill", "/PID", str(pid)]
        if tree:
            cmd.append("/T")
        if force:
            cmd.append("/F")
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    try:
        os.kill(pid, signal.SIGTERM if force else signal.SIGTERM)
    except OSError:
        return
    deadline = time.time() + 5
    while time.time() < deadline:
        if not _pid_alive(pid):
            return
        time.sleep(0.1)
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass


def _pids_on_port(port: int) -> set[int]:
    if not port:
        return set()
    pids: set[int] = set()
    if IS_WINDOWS:
        try:
            result = subprocess.run(
                ["netstat", "-ano", "-p", "TCP"],
                capture_output=True,
                text=True,
                timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired):
            return pids
        for line in (result.stdout or "").splitlines():
            if "LISTENING" not in line.upper():
                continue
            cols = line.split()
            if len(cols) < 5:
                continue
            local = cols[1]
            if not local.endswith(f":{port}"):
                continue
            try:
                pids.add(int(cols[-1]))
            except ValueError:
                pass
        return pids
    lsof = shutil.which("lsof")
    if lsof:
        try:
            result = subprocess.run(
                [lsof, "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"],
                capture_output=True,
                text=True,
                timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired):
            return pids
        for item in (result.stdout or "").split():
            if item.isdigit():
                pids.add(int(item))
    return pids


def _open_url(url: str) -> None:
    try:
        webbrowser.open(url)
        _log(f"已打开 {url}")
    except Exception:
        _log(f"请手动打开 {url}")


def _readiness_payload(
    *,
    host: str,
    port: int,
    data_dir: Path,
    runtime_file: Path,
    web_dist: Path,
    server_pid: int = 0,
) -> dict[str, Any]:
    display_host = _health_host(host)
    return {
        "ready": True,
        "host": host,
        "port": int(port),
        "url": f"http://{display_host}:{port}",
        "api_port": int(port),
        "engine_pid": os.getpid(),
        "server_pid": int(server_pid or 0),
        "version": package_version(),
        "reused": False,
        "data_dir": str(data_dir),
        "runtime_file": str(runtime_file),
        "web_dist": str(web_dist),
        "started_at": _now(),
    }


def _build_env(
    args: argparse.Namespace,
    *,
    host: str,
    port: int,
    data_dir: Path,
    runtime_file: Path,
    web_dist: Path,
) -> dict[str, str]:
    env = os.environ.copy()
    old_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(API_DIR) + ((os.pathsep + old_pythonpath) if old_pythonpath else "")
    env["HAOYUAN_HOST"] = host
    env["HAOYUAN_PORT"] = str(port)
    env["HAOYUAN_PORT_STRICT"] = "1"
    env["HAOYUAN_DATA_DIR"] = str(data_dir)
    env["HAOYUAN_RUNTIME_FILE"] = str(runtime_file)
    env["HAOYUAN_WEB_DIST_DIR"] = str(web_dist)
    env["HAOYUAN_VERSION"] = package_version()
    config = _resolve_config(args)
    env["HAOYUAN_CONFIG"] = str(config)
    if getattr(args, "plugins_dir", None):
        env["HAOYUAN_PLUGINS_DIR"] = str(Path(args.plugins_dir).expanduser().resolve())
    if getattr(args, "skills_dir", None):
        env["HAOYUAN_SKILLS_DIR"] = str(Path(args.skills_dir).expanduser().resolve())
    return env


def _ensure_config(python: Path, env: dict[str, str]) -> None:
    code = "from configs.secrets import ensure_config_file; ensure_config_file()"
    _run([str(python), "-c", code], cwd=API_DIR, env=env, check=False, capture=True)


def _spawn_server(
    python: Path,
    env: dict[str, str],
    log_path: Path,
    *,
    foreground: bool,
) -> tuple[subprocess.Popen, Any | None]:
    cmd = [str(python), "main.py"]
    if foreground:
        proc = subprocess.Popen(cmd, cwd=str(API_DIR), env=env)
        return proc, None

    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_handle = log_path.open("a", encoding="utf-8", buffering=1)
    kwargs: dict[str, Any] = {
        "cwd": str(API_DIR),
        "env": env,
        "stdin": subprocess.DEVNULL,
        "stdout": log_handle,
        "stderr": subprocess.STDOUT,
    }
    if IS_WINDOWS:
        kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(cmd, **kwargs)
    return proc, log_handle


def _log_tail(path: Path, limit: int = 4000) -> str:
    try:
        data = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return data[-limit:]


def _wait_ready(
    host: str,
    port: int,
    proc: subprocess.Popen,
    *,
    timeout: float,
    log_path: Path,
    parent_pid: int = 0,
) -> bool:
    deadline = time.time() + max(5.0, timeout)
    while time.time() < deadline:
        if proc.poll() is not None:
            return False
        if parent_pid > 0 and not _pid_alive(parent_pid):
            return False
        if _is_healthy(host, port):
            return True
        time.sleep(0.5)
    return False


def _monitor(
    proc: subprocess.Popen,
    *,
    runtime_file: Path,
    lock_file: Path,
    parent_pid: int,
) -> int:
    stop = threading.Event()

    def handle_signal(_signum: int, _frame: Any) -> None:
        stop.set()

    for sig_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, handle_signal)
            except (OSError, ValueError):
                pass

    while proc.poll() is None:
        if stop.is_set():
            _kill_pid(proc.pid)
            break
        if parent_pid > 0 and not _pid_alive(parent_pid):
            _kill_pid(proc.pid)
            break
        time.sleep(0.5)

    code = proc.wait()
    try:
        runtime_file.unlink()
    except OSError:
        pass
    _release_lock(lock_file)
    return int(code or 0)


def _read_runtime(args: argparse.Namespace) -> tuple[Path, dict[str, Any], bool]:
    data_dir = _resolve_data_dir(args)
    runtime_file = _resolve_runtime_file(args, data_dir)
    data = _read_json(runtime_file)
    port = int(data.get("api_port") or 0)
    host = str(data.get("host") or DEFAULT_HOST)
    ready = _is_healthy(host, port)
    return runtime_file, data, ready


def _print_ready(payload: dict[str, Any]) -> None:
    print(READY_PREFIX + json.dumps(payload, ensure_ascii=False), flush=True)


def _base_port(args: argparse.Namespace) -> int:
    if getattr(args, "port", None) is not None:
        return int(args.port)
    return int(os.getenv("HAOYUAN_PORT", str(DEFAULT_PORT)) or DEFAULT_PORT)


def _base_host(args: argparse.Namespace) -> str:
    return getattr(args, "host", None) or os.getenv("HAOYUAN_HOST") or DEFAULT_HOST


def _terminate_instance(runtime_file: Path, lock_file: Path, data: dict, *, port_fallback: int = 0) -> set[int]:
    pids: set[int] = set()
    for key in ("server_pid", "engine_pid"):
        try:
            pid = int(data.get(key) or 0)
        except (TypeError, ValueError):
            pid = 0
        if pid > 0:
            pids.add(pid)
    port = int(data.get("api_port") or 0) or int(port_fallback or 0)
    if port:
        pids.update(_pids_on_port(port))
    for pid in sorted(pids):
        # Do not kill the whole Windows process tree here: an in-app updater or
        # restart helper is spawned by the running API process, and killing the
        # tree would also terminate the freshly launched replacement engine.
        _kill_pid(pid)
    try:
        runtime_file.unlink()
    except OSError:
        pass
    _release_lock(lock_file)
    return pids


def _runtime_belongs_to(existing: dict, data_dir: Path) -> bool:
    """Whether a runtime payload describes the instance for ``data_dir``.

    A runtime file can be shared via an inherited HAOYUAN_RUNTIME_FILE. Never
    treat (or stop) an unrelated instance as "already running" just because it
    answers on the same runtime path the caller passed in.
    """
    recorded = str(existing.get("data_dir") or "").strip()
    if not recorded:
        return True
    try:
        return Path(recorded).expanduser().resolve() == Path(data_dir).expanduser().resolve()
    except OSError:
        return False


def _instance_data_dir(base_data_dir: Path, port: int) -> Path:
    return base_data_dir.parent / f"{base_data_dir.name}-{port}"


def _allocate_additional_instance(
    host: str,
    base_port: int,
    base_data_dir: Path,
) -> tuple[int, Path, Path, Path]:
    for offset in range(PORT_TRIES):
        port = int(base_port) + offset
        if _port_in_use(host, port):
            continue
        data_dir = _instance_data_dir(base_data_dir, port)
        runtime_file = (data_dir / "runtime.json").resolve()
        data = _read_json(runtime_file)
        if data and _is_healthy(str(data.get("host") or host), int(data.get("api_port") or 0)):
            continue
        lock_file = data_dir / "engine.lock"
        if _acquire_lock(lock_file):
            return port, data_dir, runtime_file, lock_file
    raise EngineError(
        f"在 {base_port} 附近找不到可用的附加实例端口（已尝试 {PORT_TRIES} 个）。"
    )


def _start_additional_instance(
    args: argparse.Namespace,
    *,
    host: str,
    base_port: int,
    base_data_dir: Path,
) -> int:
    port, data_dir, instance_runtime, instance_lock = _allocate_additional_instance(
        host, base_port, base_data_dir
    )
    _log(f"端口 {base_port} 已被占用，改在端口 {port} 启动独立实例：{data_dir}")
    try:
        return _run_serve(
            args,
            data_dir=data_dir,
            runtime_file=instance_runtime,
            lock_file=instance_lock,
            host=host,
            port_base=port,
            restart=False,
            lock_preacquired=True,
            strict_port=True,
        )
    finally:
        _release_lock(instance_lock)


def _run_serve(
    args: argparse.Namespace,
    *,
    data_dir: Path,
    runtime_file: Path,
    lock_file: Path,
    host: str,
    port_base: int,
    restart: bool,
    lock_preacquired: bool = False,
    strict_port: bool = False,
) -> int:
    data_dir.mkdir(parents=True, exist_ok=True)
    runtime_file.parent.mkdir(parents=True, exist_ok=True)
    _ensure_shared_data_config(args, data_dir)

    existing = _read_json(runtime_file)
    belongs = _runtime_belongs_to(existing, data_dir)
    existing_port = int(existing.get("api_port") or 0)
    existing_host = str(existing.get("host") or host)
    ready = belongs and bool(existing_port) and _is_healthy(existing_host, existing_port)
    if ready:
        payload = {
            **existing,
            "ready": True,
            "reused": True,
            "url": f"http://{_health_host(existing_host)}:{existing_port}",
        }
        if not payload.get("engine_pid"):
            payload["engine_pid"] = os.getpid()
        if not payload.get("server_pid"):
            payload["server_pid"] = 0
        if restart:
            _log(f"检测到运行中的豪源，先停止再重启: {payload['url']}")
            _terminate_instance(runtime_file, lock_file, existing)
            time.sleep(0.8)
        else:
            _log(f"豪源已在运行: {payload['url']}")
            _print_ready(payload)
            if args.open:
                _open_url(str(payload["url"]))
            return 0

    if runtime_file.exists() and not ready and belongs:
        try:
            runtime_file.unlink()
        except OSError:
            pass

    if not lock_preacquired and not _acquire_lock(lock_file):
        _log("检测到豪源引擎正在启动，等待其就绪 ...")
        timeout = float(getattr(args, "timeout", 180.0) or 180.0)
        deadline = time.time() + min(120.0, max(5.0, timeout))
        while time.time() < deadline:
            current = _read_json(runtime_file)
            if _runtime_belongs_to(current, data_dir):
                port_now = int(current.get("api_port") or 0)
                host_now = str(current.get("host") or host)
                if port_now and _is_healthy(host_now, port_now):
                    payload = {
                        **current,
                        "ready": True,
                        "reused": True,
                        "url": f"http://{_health_host(host_now)}:{port_now}",
                    }
                    if not payload.get("engine_pid"):
                        payload["engine_pid"] = os.getpid()
                    if not payload.get("server_pid"):
                        payload["server_pid"] = 0
                    _log(f"豪源已在运行: {payload['url']}")
                    _print_ready(payload)
                    if args.open:
                        _open_url(str(payload["url"]))
                    return 0
            if not _lock_is_held(lock_file):
                break
            time.sleep(0.5)
        if not _acquire_lock(lock_file):
            if not strict_port and not bool(getattr(args, "restart", False)):
                return _start_additional_instance(
                    args,
                    host=host,
                    base_port=port_base,
                    base_data_dir=data_dir,
                )
            raise EngineError(f"另一个豪源引擎正在启动: {lock_file}")

    detached = bool(args.detach)
    parent_pid = int(getattr(args, "parent_pid", 0) or 0)
    try:
        if parent_pid > 0 and not _pid_alive(parent_pid):
            raise EngineError("父进程已退出，停止启动豪源。")
        python, runtime_info = _ensure_runtime(args)
        web_dist = _resolve_web_dist() if args.no_web else _ensure_web(args)
        if parent_pid > 0 and not _pid_alive(parent_pid):
            raise EngineError("父进程已退出，停止启动豪源。")
        port = _find_free_port(host, port_base, strict=strict_port)
        env = _build_env(
            args,
            host=host,
            port=port,
            data_dir=data_dir,
            runtime_file=runtime_file,
            web_dist=web_dist,
        )
        if not _resolve_config(args).exists():
            _ensure_config(python, env)

        log_path = data_dir / "logs" / "api.log"
        runtime_payload = {
            "ready": False,
            "host": host,
            "api_port": port,
            "engine_pid": os.getpid(),
            "server_pid": 0,
            "version": package_version(),
            "data_dir": str(data_dir),
            "runtime_file": str(runtime_file),
            "web_dist": str(web_dist),
            "venv": str(runtime_info.get("venv") or ""),
            "parent_pid": int(getattr(args, "parent_pid", 0) or 0),
            "started_at": _now(),
            "runtime": runtime_info,
        }
        _write_json(runtime_file, runtime_payload)
        _log(f"启动引擎（{runtime_info.get('mode')}），端口 {port} ...")
        proc, log_handle = _spawn_server(
            python,
            env,
            log_path,
            foreground=not detached,
        )
        runtime_payload["server_pid"] = int(proc.pid)
        _write_json(runtime_file, runtime_payload)

        ready_ok = _wait_ready(
            host,
            port,
            proc,
            timeout=float(args.timeout),
            log_path=log_path,
            parent_pid=parent_pid,
        )
        if not ready_ok:
            tail = _log_tail(log_path)
            _kill_pid(proc.pid)
            if log_handle is not None:
                log_handle.close()
            try:
                runtime_file.unlink()
            except OSError:
                pass
            raise EngineError("服务启动超时或退出。" + (f"\n最近日志:\n{tail}" if tail else ""))

        payload = _readiness_payload(
            host=host,
            port=port,
            data_dir=data_dir,
            runtime_file=runtime_file,
            web_dist=web_dist,
            server_pid=proc.pid,
        )
        payload["venv"] = str(runtime_info.get("venv") or "")
        payload["parent_pid"] = int(getattr(args, "parent_pid", 0) or 0)
        _write_json(runtime_file, payload)
        _log(f"豪源已启动: {payload['url']}")
        _print_ready(payload)

        if args.open:
            _open_url(str(payload["url"]))

        if detached:
            if log_handle is not None:
                log_handle.close()
            return 0

        try:
            return _monitor(
                proc,
                runtime_file=runtime_file,
                lock_file=lock_file,
                parent_pid=int(args.parent_pid or 0),
            )
        finally:
            if log_handle is not None:
                log_handle.close()
    finally:
        _release_lock(lock_file)


def _serve_single(args: argparse.Namespace) -> int:
    data_dir = _resolve_data_dir(args)
    runtime_file = _resolve_runtime_file(args, data_dir)
    return _run_serve(
        args,
        data_dir=data_dir,
        runtime_file=runtime_file,
        lock_file=data_dir / "engine.lock",
        host=_base_host(args),
        port_base=_base_port(args),
        restart=bool(args.restart),
        strict_port=bool(getattr(args, "strict_port", False)),
    )


def _serve_multi(args: argparse.Namespace) -> int:
    """Compatibility entry for deploy scripts: always reuse the shared instance.

    Every install mode now shares one user-level data directory, so a second
    launch must attach to the healthy instance instead of creating an isolated
    ``data-<port>`` database.
    """
    base_data_dir = _resolve_data_dir(args)
    runtime_file = _resolve_runtime_file(args, base_data_dir)
    lock_file = base_data_dir / "engine.lock"
    host = _base_host(args)

    def primary_health() -> int:
        data = _read_json(runtime_file)
        port = int(data.get("api_port") or 0)
        if port and _is_healthy(str(data.get("host") or host), port):
            return port
        return 0

    if not bool(args.restart) and not primary_health() and _lock_is_held(lock_file):
        _log("检测到豪源实例正在启动，等待其就绪 ...")
        deadline = time.time() + min(120.0, float(getattr(args, "timeout", 180.0) or 180.0))
        while time.time() < deadline:
            if primary_health():
                break
            if not _lock_is_held(lock_file):
                break
            time.sleep(1.0)
        if not primary_health() and _lock_is_held(lock_file):
            pid = _lock_owner_pid(lock_file)
            raise EngineError(
                f"已有豪源引擎（PID {pid}）正在运行但尚未就绪，请稍后重试或先运行 stop。"
            )

    return _serve_single(args)


def _maybe_reexec_updated(args: argparse.Namespace) -> int | None:
    """Run a previously staged engine (desktop / VS Code archive updates).

    Returns the child exit code when the staged engine was used, otherwise
    ``None`` so the caller continues with the bundled engine. The staged
    engine runs as a child instead of replacing this process: on Windows
    ``os.execve`` starts a new process and exits the current one with status 0,
    which makes desktop/VS Code shells believe the engine failed before ready.
    """
    if os.getenv("HAOYUAN_UPDATED_ENGINE", "").strip() == "1":
        return None
    try:
        data_dir = _resolve_data_dir(args)
    except Exception:
        return None
    try:
        spec = json.loads((data_dir / "updates" / "active.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    engine = Path(str(spec.get("engine") or "")).expanduser()
    if not engine.is_file():
        return None
    try:
        if engine.resolve() == Path(__file__).resolve():
            return None
    except OSError:
        return None
    staged_version = str(spec.get("version") or "").strip()
    if not staged_version:
        try:
            staged_version = str(
                json.loads((engine.parent.parent / "package.json").read_text(encoding="utf-8")).get("version") or ""
            ).strip()
        except (OSError, ValueError):
            staged_version = ""
    current_version = package_version()
    if (
        staged_version
        and current_version
        and current_version != "0.0.0"
        and _version_key(staged_version) < _version_key(current_version)
    ):
        _log(f"忽略较旧的已更新引擎: {engine}（{staged_version} < {current_version}）")
        return None
    env = os.environ.copy()
    env["HAOYUAN_UPDATED_ENGINE"] = "1"
    web_dist = Path(str(spec.get("web_dist") or "")).expanduser()
    if web_dist.is_dir():
        env["HAOYUAN_WEB_DIST_DIR"] = str(web_dist)
    _log(f"使用已更新的引擎: {engine}")
    try:
        result = subprocess.run(
            [sys.executable, str(engine), *sys.argv[1:]],
            env=env,
        )
    except OSError as exc:
        _warn(f"已更新的引擎启动失败，继续使用内置引擎: {exc}")
        return None
    return int(result.returncode or 0)


def cmd_serve(args: argparse.Namespace) -> int:
    global JSON_MODE
    JSON_MODE = bool(args.json)
    handoff = _maybe_reexec_updated(args)
    if handoff is not None:
        return handoff
    if getattr(args, "multi", False):
        return _serve_multi(args)
    return _serve_single(args)


def cmd_status(args: argparse.Namespace) -> int:
    global JSON_MODE
    JSON_MODE = bool(args.json)
    runtime_file, data, ready = _read_runtime(args)
    payload = {
        "runtime_file": str(runtime_file),
        **data,
        "running": bool(ready),
        "ready": bool(ready),
    }
    if ready:
        host = str(data.get("host") or DEFAULT_HOST)
        port = int(data.get("api_port") or 0)
        payload["url"] = f"http://{_health_host(host)}:{port}"
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        if ready:
            _log(f"运行中: {payload.get('url')}（PID {data.get('server_pid') or data.get('engine_pid')}）")
        else:
            _log(f"未运行（{runtime_file}）")
    return 0 if ready else 1


def cmd_stop(args: argparse.Namespace) -> int:
    global JSON_MODE
    JSON_MODE = bool(args.json)
    data_dir = _resolve_data_dir(args)
    runtime_file, data, ready = _read_runtime(args)
    explicit_port = int(args.port) if getattr(args, "port", None) else 0
    data_port = int(data.get("api_port") or 0)
    port = explicit_port or data_port
    pids: set[int] = set()
    # The runtime PIDs only belong to the instance that owns this runtime file.
    # When an explicit --port targets another instance, only match by port.
    if not explicit_port:
        for key in ("server_pid", "engine_pid"):
            try:
                pid = int(data.get(key) or 0)
            except (TypeError, ValueError):
                pid = 0
            if pid > 0:
                pids.add(pid)
    if port:
        pids.update(_pids_on_port(port))
    # A stuck engine can hold the lock without ever writing a ready runtime;
    # include the live lock owner so `stop` reliably recovers that state.
    lock_path = data_dir / "engine.lock"
    if _lock_owner_status(lock_path) == "live":
        owner = _lock_owner_pid(lock_path)
        if owner > 0:
            pids.add(owner)
    for pid in sorted(pids):
        _kill_pid(pid)
    try:
        runtime_file.unlink()
    except OSError:
        pass
    if not explicit_port or explicit_port == data_port:
        _release_lock(lock_path)
    payload = {"stopped": True, "pids": sorted(pids), "port": port, "runtime_file": str(runtime_file)}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        _log("已停止。" if pids or ready else "没有正在运行的豪源。")
    return 0


def cmd_setup(args: argparse.Namespace) -> int:
    global JSON_MODE
    JSON_MODE = bool(args.json)
    data_dir = _resolve_data_dir(args)
    data_dir.mkdir(parents=True, exist_ok=True)
    _ensure_shared_data_config(args, data_dir)
    runtime_file = _resolve_runtime_file(args, data_dir)
    python, runtime_info = _ensure_runtime(args)
    if args.web:
        web_dist = _ensure_web(args)
    else:
        web_dist = _resolve_web_dist()
    env = _build_env(
        args,
        host=args.host or DEFAULT_HOST,
        port=int(args.port or DEFAULT_PORT),
        data_dir=data_dir,
        runtime_file=runtime_file,
        web_dist=web_dist,
    )
    _ensure_config(python, env)
    payload = {
        "ok": True,
        "python": str(python),
        "runtime": runtime_info,
        "web_dist": str(web_dist),
        "data_dir": str(data_dir),
        "config": str(_resolve_config(args)),
        "version": package_version(),
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        _log(f"依赖就绪: {python}")
        _log(f"前端: {web_dist}")
        _log(f"数据目录: {data_dir}")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    global JSON_MODE
    JSON_MODE = bool(args.json)
    checks: list[dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str, *, critical: bool = False) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail, "critical": critical})

    py_version = platform.python_version()
    add("python", sys.version_info >= (3, 10), f"Python {py_version}", critical=True)

    node_ok, node_detail = _node_check()
    add("node", node_ok, node_detail)

    venv = _default_venv(args)
    vpy = _venv_python(venv)
    add("venv", vpy.is_file(), str(venv))
    add("backend-deps", vpy.is_file() and _deps_ok(vpy), ", ".join(CORE_IMPORT_MODULES))
    constraints = _pip_constraint_vars()
    add(
        "pip-constraints",
        True,
        f"检测到 {', '.join(constraints)}（豪源安装依赖时会自动忽略）" if constraints else "无全局 pip 约束",
    )

    web_dist = _resolve_web_dist()
    add("web-dist", (web_dist / "index.html").is_file(), str(web_dist), critical=True)

    data_dir = _resolve_data_dir(args)
    _ensure_shared_data_config(args, data_dir)
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        probe = data_dir / ".doctor-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        add("data-dir", True, str(data_dir), critical=True)
    except OSError as exc:
        add("data-dir", False, f"{data_dir}（{exc}）", critical=True)

    config = _resolve_config(args)
    try:
        config.parent.mkdir(parents=True, exist_ok=True)
        probe = config.parent / ".doctor-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        add("config-dir", True, str(config), critical=True)
    except OSError as exc:
        add("config-dir", False, f"{config}（{exc}）", critical=True)

    runtime_file, data, ready = _read_runtime(args)
    add("runtime", ready, f"{runtime_file} -> {data.get('api_port') or 'n/a'}")
    npm = _npm_command()
    add("npm", bool(npm), npm or "not found")
    if npm:
        prefix, prefix_writable = _npm_global_prefix()
        detail = prefix or "unknown"
        if not prefix_writable:
            detail += (
                "（当前用户不可写，npm install -g 会报 EACCES；请改用 nvm/fnm，"
                "或执行 npm config set prefix \"$HOME/.npm-global\" 并把 bin 加入 PATH，勿用 sudo）"
            )
        add("npm-prefix", prefix_writable, detail)

    plugins = API_DIR / "plugins"
    add("plugins", plugins.is_dir(), str(plugins))
    skills = API_DIR / "skills"
    add("skills", skills.is_dir(), str(skills))

    critical_ok = all(item["ok"] for item in checks if item["critical"])
    payload = {"ok": critical_ok, "checks": checks, "platform": platform.platform()}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for item in checks:
            mark = "OK" if item["ok"] else "FAIL"
            _log(f"[{mark}] {item['name']}: {item['detail']}")
    return 0 if critical_ok else 1


def cmd_version(args: argparse.Namespace) -> int:
    version = package_version()
    if getattr(args, "json", False):
        print(json.dumps({"version": version}, ensure_ascii=False))
    else:
        print(version)
    return 0


def _git_pull_latest() -> None:
    """Fast-forward the source checkout to the latest remote branch."""
    root = ROOT
    if not (root / ".git").is_dir():
        _log("当前不是 git 工作区，跳过拉取（直接部署当前代码）。")
        return
    git = shutil.which("git")
    if not git:
        _warn("未找到 git，跳过拉取（直接部署当前代码）。")
        return
    remote = os.getenv("HAOYUAN_UPDATE_REMOTE", "origin").strip() or "origin"
    branch = os.getenv("HAOYUAN_UPDATE_BRANCH", "master").strip() or "master"
    github_repo = os.getenv("HAOYUAN_UPDATE_GITHUB_REPO", "superneo2026/hao-yuan").strip() or "superneo2026/hao-yuan"
    github_url = f"https://github.com/{github_repo}.git"
    status = _run([git, "-C", str(root), "status", "--porcelain"], capture=True)
    if status.returncode == 0 and (status.stdout or "").strip():
        _warn("工作区有未提交修改，跳过 git 拉取，直接部署当前代码。")
        return
    _log(f"拉取最新代码: {remote}/{branch} ...")
    fetch_ref = f"{remote}/{branch}"
    fetch = _run([git, "-C", str(root), "fetch", "--prune", remote, branch], capture=True)
    if fetch.returncode != 0:
        _warn(f"git fetch {remote}/{branch} 失败，尝试从 GitHub 拉取 ...")
        fetch = _run(
            [git, "-C", str(root), "fetch", "--prune", github_url, f"+{branch}:refs/remotes/github/{branch}"],
            capture=True,
        )
        if fetch.returncode != 0:
            _warn("git fetch 失败（Gitee 与 GitHub 均不可用），继续使用当前代码部署。")
            return
        fetch_ref = f"github/{branch}"
        _log("已从 GitHub 拉取最新代码。")
    merge = _run(
        [git, "-C", str(root), "merge", "--ff-only", fetch_ref],
        capture=True,
    )
    if merge.returncode != 0:
        _warn("git merge --ff-only 失败（本地可能领先或存在分叉），继续使用当前代码部署。")
        return
    _log("代码已更新到最新版本。")


def _install_backend_deps(python: Path) -> None:
    """Reinstall backend dependencies so new requirements are picked up."""
    requirements = API_DIR / "requirements.txt"
    if not requirements.is_file():
        return
    try:
        _pip_install(python, ["-r", str(requirements)], label="更新后端依赖")
    except EngineError as exc:
        _warn(f"后端依赖更新失败，继续使用现有依赖: {exc}")


def _stop_running_instance(data_dir: Path, runtime_file: Path, *, port: int = 0) -> None:
    """Stop the instance owning ``runtime_file`` so a fresh build can start."""
    lock_file = data_dir / "engine.lock"
    existing = _read_json(runtime_file)
    port = port or int(existing.get("api_port") or 0)
    if not existing and not lock_file.exists() and not (port and _pids_on_port(port)):
        return
    _log("停止正在运行的旧服务 ...")
    pids = _terminate_instance(runtime_file, lock_file, existing, port_fallback=port)
    if pids:
        _log(f"已停止进程: {', '.join(str(pid) for pid in sorted(pids))}")
    time.sleep(0.8)


def cmd_deploy(args: argparse.Namespace) -> int:
    """Pull latest code, reinstall deps, rebuild web and restart the service."""
    global JSON_MODE
    JSON_MODE = bool(args.json)
    handoff = _maybe_reexec_updated(args)
    if handoff is not None:
        return handoff

    if not getattr(args, "no_pull", False):
        _git_pull_latest()

    data_dir = _resolve_data_dir(args)
    data_dir.mkdir(parents=True, exist_ok=True)
    runtime_file = _resolve_runtime_file(args, data_dir)

    python, runtime_info = _ensure_runtime(args)
    _log(f"运行时: {python}（{runtime_info.get('mode')}）")
    _install_backend_deps(python)

    host = _base_host(args)
    base_port = _base_port(args)
    _stop_running_instance(data_dir, runtime_file, port=base_port)

    # Force a full frontend rebuild even when an old dist/index.html exists.
    args.rebuild_web = not getattr(args, "no_build_web", False)
    return _run_serve(
        args,
        data_dir=data_dir,
        runtime_file=runtime_file,
        lock_file=data_dir / "engine.lock",
        host=host,
        port_base=base_port,
        restart=False,
        strict_port=bool(getattr(args, "strict_port", False)),
    )


def cmd_update(args: argparse.Namespace) -> int:
    """Check Gitee and optionally pull/build/restart. Used by CLI and clients."""
    from core import updater

    data_dir = _resolve_data_dir(args)
    result = updater.check_update(data_dir=data_dir)
    available = bool(result.get("available"))
    current = result.get("current") or {}
    latest = result.get("latest") or {}
    if getattr(args, "check", False):
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if available else 3
    if not available:
        _log(f"当前已是最新版本 v{current.get('version') or package_version()}")
        return 0
    _log(
        f"发现新版本: v{current.get('version') or package_version()} -> "
        f"v{latest.get('version') or '?'}（{latest.get('commit', '')[:8]}）"
    )
    if not getattr(args, "yes", False):
        try:
            answer = input("是否现在更新？[y/N] ").strip().lower()
        except EOFError:
            answer = ""
        if answer not in ("y", "yes", "是"):
            _log("已取消更新。")
            return 0
    state = updater.apply_update(data_dir)
    for line in state.get("logs") or []:
        _log(line)
    if state.get("status") == "error":
        _warn(state.get("error") or state.get("message") or "更新失败")
        return 1
    _log(state.get("message") or "更新完成")
    return 0


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--host", default=os.getenv("HAOYUAN_HOST", DEFAULT_HOST))
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--runtime-file", default=None)
    parser.add_argument("--config", default=None)
    parser.add_argument("--venv", default=None)
    parser.add_argument("--python", default=None)
    parser.add_argument("--bundled", action="store_true", help="使用当前解释器（嵌入式运行时）")
    parser.add_argument("--skip-install", action="store_true", help="不自动创建 venv / 安装依赖")
    parser.add_argument("--plugins-dir", default=None)
    parser.add_argument("--skills-dir", default=None)
    parser.add_argument("--json", action="store_true")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="haoyuan-engine", description="HaoYuan unified engine runtime")
    parser.add_argument("--version", "-V", action="store_true", help="显示版本")
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="启动引擎（前台；可用 --detach 后台）")
    _add_common(serve)
    serve.add_argument("--open", action="store_true", help="启动后打开浏览器")
    serve.add_argument("--no-open", action="store_true", help="不打开浏览器（默认行为，兼容旧脚本）")
    serve.add_argument("--detach", action="store_true", help="后台启动后立即退出")
    serve.add_argument("--restart", action="store_true", help="先停止已有实例再启动")
    serve.add_argument("--multi", action="store_true", help="兼容参数：已有实例在运行时直接复用（不再创建独立数据目录）")
    serve.add_argument("--strict-port", action="store_true", help="端口被占用时失败而不是顺延")
    serve.add_argument("--timeout", type=float, default=180.0)
    serve.add_argument("--parent-pid", type=int, default=0, help="父进程退出时自动停止")
    serve.add_argument("--no-web", action="store_true", help="不检查/构建前端（开发模式）")
    serve.add_argument("--no-build-web", action="store_true", help="不构建前端；缺少 web/dist 时失败")
    serve.add_argument("--rebuild-web", action="store_true", help="强制重新构建前端")

    deploy = sub.add_parser("deploy", help="拉取最新代码、重装依赖、重建前端并重启服务")
    _add_common(deploy)
    deploy.add_argument("--open", action="store_true", help="启动后打开浏览器")
    deploy.add_argument("--detach", action="store_true", help="后台启动后立即退出")
    deploy.add_argument("--no-pull", action="store_true", help="跳过 git 拉取，直接部署当前代码")
    deploy.add_argument("--no-web", action="store_true", help="跳过前端构建")
    deploy.add_argument("--no-build-web", action="store_true", help="不构建前端；缺少 web/dist 时失败")
    deploy.add_argument("--strict-port", action="store_true", help="端口被占用时失败而不是顺延")
    deploy.add_argument("--timeout", type=float, default=180.0)
    deploy.add_argument("--parent-pid", type=int, default=0, help="父进程退出时自动停止")

    status = sub.add_parser("status", help="查看引擎状态")
    _add_common(status)

    stop = sub.add_parser("stop", help="停止引擎")
    _add_common(stop)

    setup = sub.add_parser("setup", help="准备 Python 运行时和可选前端构建")
    _add_common(setup)
    setup.add_argument("--web", action="store_true", help="构建前端（缺少 dist 时）")
    setup.add_argument("--no-build-web", action="store_true")
    setup.add_argument("--rebuild-web", action="store_true")

    doctor = sub.add_parser("doctor", help="诊断运行环境")
    _add_common(doctor)

    version = sub.add_parser("version", help="显示版本")
    _add_common(version)

    update = sub.add_parser("update", help="检查/安装 Gitee 最新版本")
    _add_common(update)
    update.add_argument("--check", action="store_true", help="只检查不更新")
    update.add_argument("--yes", "-y", action="store_true", help="跳过确认")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "version", False):
        print(package_version())
        return 0
    if not getattr(args, "command", None):
        parser.print_help()
        return 2
    handler = globals().get(f"cmd_{args.command}")
    if handler is None:
        parser.error(f"未知命令: {args.command}")
        return 2
    try:
        return int(handler(args))
    except EngineError as exc:
        _warn(str(exc))
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
