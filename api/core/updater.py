from __future__ import annotations

"""Git/archive based self-update for every HaoYuan client.

The engine is the single updater implementation. Web, terminal, desktop and
VS Code all call these helpers (directly or through the update API), so the
comparison, download, backup and restart rules never diverge per client.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

DEFAULT_REPO = "neo163/hao-yuan"
DEFAULT_BRANCH = "master"
DEFAULT_GITEE = "https://gitee.com"
DEFAULT_GITHUB_REPO = "superneo2026/hao-yuan"
UPDATE_LOCK = threading.Lock()


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, "").strip() or default


def repo_slug() -> str:
    return _env("HAOYUAN_UPDATE_REPO", DEFAULT_REPO)


def branch_name() -> str:
    return _env("HAOYUAN_UPDATE_BRANCH", DEFAULT_BRANCH)


def gitee_base() -> str:
    return _env("HAOYUAN_UPDATE_GITEE", DEFAULT_GITEE).rstrip("/")


def github_repo_slug() -> str:
    return _env("HAOYUAN_UPDATE_GITHUB_REPO", DEFAULT_GITHUB_REPO)


def repo_url() -> str:
    return _env("HAOYUAN_UPDATE_GIT_URL", f"{gitee_base()}/{repo_slug()}.git")


def github_repo_url() -> str:
    return f"https://github.com/{github_repo_slug()}.git"


def raw_package_urls() -> list[str]:
    urls = [
        f"{gitee_base()}/{repo_slug()}/raw/{branch_name()}/package.json",
        f"https://raw.githubusercontent.com/{github_repo_slug()}/{branch_name()}/package.json",
    ]
    custom = _env("HAOYUAN_UPDATE_PACKAGE_URL")
    if custom:
        urls.insert(0, custom)
    return list(dict.fromkeys(urls))


def raw_package_url() -> str:
    return raw_package_urls()[0]


def github_archive_url() -> str:
    return f"https://codeload.github.com/{github_repo_slug()}/zip/refs/heads/{branch_name()}"


def gitee_archive_url() -> str:
    return f"{gitee_base()}/{repo_slug()}/repository/archive/{branch_name()}.zip"


def archive_urls() -> list[str]:
    # Gitee is the primary source; GitHub is the fallback so a single reachable
    # host is enough to download the update package.
    urls: list[str] = []
    custom = _env("HAOYUAN_UPDATE_ARCHIVE_URL")
    if custom:
        urls.append(custom)
    urls.append(gitee_archive_url())
    urls.append(github_archive_url())
    return list(dict.fromkeys(urls))


def archive_url() -> str:
    return archive_urls()[0]


def current_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _run(
    cmd: list[str],
    cwd: Path | None = None,
    timeout: float = 120,
    *,
    drop_env: set[str] | None = None,
) -> dict[str, Any]:
    env = os.environ.copy()
    env.setdefault("GIT_TERMINAL_PROMPT", "0")
    if drop_env:
        for key in list(env):
            if key.upper() in drop_env:
                env.pop(key, None)
    try:
        result = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
        return {
            "ok": result.returncode == 0,
            "code": result.returncode,
            "out": (result.stdout or "").strip(),
            "err": (result.stderr or "").strip(),
        }
    except FileNotFoundError:
        return {"ok": False, "code": -1, "out": "", "err": f"command not found: {cmd[0]}"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "code": -2, "out": "", "err": f"timeout: {' '.join(cmd)}"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "code": -3, "out": "", "err": f"{type(exc).__name__}: {exc}"}


def _load_version(root: Path) -> str:
    try:
        data = json.loads((root / "package.json").read_text(encoding="utf-8"))
        return str(data.get("version") or "").strip()
    except (OSError, ValueError):
        return ""


def _version_key(value: str) -> tuple:
    text = str(value or "").strip().lstrip("vV")
    core, _, pre = text.partition("-")
    parts = []
    for piece in core.split("."):
        try:
            parts.append(int(piece))
        except ValueError:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    pre_key = 0
    if pre:
        match = re.match(r"(\d+)", pre)
        pre_key = int(match.group(1)) if match else 1 << 30
    return (*parts[:3], pre_key)


def _git(root: Path, *args: str, timeout: float = 120) -> dict[str, Any]:
    return _run(["git", "-C", str(root), *args], timeout=timeout)


def _has_git_checkout(root: Path) -> bool:
    return (root / ".git").exists() and _run(["git", "--version"], timeout=20)["ok"]


def _is_dirty(root: Path) -> bool:
    result = _git(root, "status", "--porcelain")
    return bool(result["ok"] and result["out"].strip())


def _local_commit(root: Path) -> str:
    result = _git(root, "rev-parse", "HEAD", timeout=30)
    return result["out"] if result["ok"] else ""


def _remote_commit() -> str:
    for url in (repo_url(), github_repo_url()):
        result = _run(
            ["git", "ls-remote", url, f"refs/heads/{branch_name()}"],
            timeout=45,
        )
        if result["ok"] and result["out"]:
            line = result["out"].splitlines()[0]
            commit = line.split()[0] if line else ""
            if commit:
                return commit
    return ""


def _remote_version_http() -> str:
    for base in raw_package_urls():
        try:
            url = base + f"?t={int(time.time())}"
            req = urllib.request.Request(url, headers={"User-Agent": "HaoYuan-Updater"})
            with urllib.request.urlopen(req, timeout=20) as response:
                data = json.loads(response.read().decode("utf-8", errors="replace"))
            version = str(data.get("version") or "").strip()
            if version:
                return version
        except Exception:  # noqa: BLE001
            continue
    return ""


def _remote_version_git(root: Path, ref: str = "") -> str:
    # Source checkouts already have the full history after fetch, so read the
    # version straight from the fetched ref without a second HTTP request.
    ref = ref or f"origin/{branch_name()}"
    result = _git(root, "show", f"{ref}:package.json", timeout=30)
    if not result["ok"]:
        return ""
    try:
        return str(json.loads(result["out"]).get("version") or "").strip()
    except ValueError:
        return ""


def _fetch_ref(root: Path) -> tuple[str, dict[str, Any]]:
    """Fetch the latest branch from Gitee, falling back to GitHub.

    Returns ``(ref, result)`` where ``ref`` is the local ref that holds the
    fetched commit (``origin/<branch>`` or ``github/<branch>``), or ``""`` when
    both sources are unreachable. Gitee is always tried first so a single
    reachable host is enough for check and update.
    """
    branch = branch_name()
    gitee = _git(root, "fetch", "--prune", "origin", branch, timeout=120)
    if gitee["ok"]:
        return f"origin/{branch}", gitee
    github = _git(
        root,
        "fetch",
        "--prune",
        github_repo_url(),
        f"+{branch}:refs/remotes/github/{branch}",
        timeout=120,
    )
    if github["ok"]:
        return f"github/{branch}", github
    return "", github


def _runtime_info(root: Path) -> dict[str, Any]:
    mode = _env("HAOYUAN_INSTALL_MODE").lower()
    git = _has_git_checkout(root)
    return {
        "root": str(root),
        "client": _env("HAOYUAN_CLIENT", "web").lower(),
        "install_mode": mode or ("source" if git else "packaged"),
        "source": "git" if git else "archive",
        "version": _load_version(root),
        "commit": _local_commit(root) if git else "",
        "dirty": _is_dirty(root) if git else False,
        "branch": branch_name(),
        "repo": repo_slug(),
        "repo_url": repo_url(),
    }


def check_update(fetch: bool = True, data_dir: Path | None = None) -> dict[str, Any]:
    root = current_root()
    info = _runtime_info(root)
    remote_commit = ""
    remote_version = ""
    if info["source"] == "git":
        ref = f"origin/{branch_name()}"
        resolved = True
        if fetch:
            fetched_ref, _ = _fetch_ref(root)
            resolved = bool(fetched_ref)
            if fetched_ref:
                ref = fetched_ref
        if resolved:
            remote_commit = _local_commit_rev(root, ref) or _remote_commit()
            remote_version = _remote_version_git(root, ref) or _remote_version_http()
        else:
            remote_commit = _remote_commit()
            remote_version = _remote_version_http()
    else:
        remote_commit = _remote_commit()
        remote_version = _remote_version_http()

    available = False
    reason = ""
    if not remote_version and not remote_commit:
        reason = "无法连接 Gitee 更新源"
    elif remote_version and _version_key(remote_version) > _version_key(info["version"]):
        available = True
        reason = "发现新版本"
    elif (
        info["source"] == "git"
        and remote_commit
        and info["commit"]
        and remote_commit != info["commit"]
    ):
        available = True
        reason = "发现新提交"

    pending = read_applied(data_dir) if data_dir else {}
    if not available and pending:
        available = True
        reason = "更新已就绪，等待重启生效"

    return {
        "available": available,
        "reason": reason,
        "pending_restart": bool(pending),
        "current": info,
        "latest": {
            "version": remote_version,
            "commit": remote_commit,
            "branch": branch_name(),
            "repo": repo_slug(),
            "archive_url": archive_url(),
            "package_url": raw_package_url(),
        },
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def _local_commit_rev(root: Path, ref: str) -> str:
    result = _git(root, "rev-parse", ref, timeout=30)
    return result["out"] if result["ok"] else ""


def _read_state(data_dir: Path) -> dict[str, Any]:
    try:
        data = json.loads((data_dir / "update_state.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_state(data_dir: Path, patch: dict[str, Any]) -> dict[str, Any]:
    data_dir.mkdir(parents=True, exist_ok=True)
    state = _read_state(data_dir)
    state.update(patch)
    state["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    path = data_dir / "update_state.json"
    temp = path.with_name(f".{path.name}.tmp")
    try:
        temp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, path)
    except OSError:
        try:
            path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError:
            pass
    return state


def read_state(data_dir: Path) -> dict[str, Any]:
    return _read_state(data_dir)


def _applied_marker(data_dir: Path) -> Path:
    return data_dir / "updates" / "applied.json"


def read_applied(data_dir: Path) -> dict[str, Any]:
    """Return the marker written once new code has landed but before restart.

    A source (git) update fast-forwards the checkout first and only then
    installs deps, builds the web UI and restarts. If any of those steps fails
    the on-disk version already equals the remote version, so a naive retry
    would report "已是最新版本" and never finish. This marker keeps the update
    visible/pending until a server actually boots from the new code.
    """
    try:
        data = json.loads(_applied_marker(data_dir).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_applied(data_dir: Path, version: str, commit: str, built: bool = False) -> None:
    path = _applied_marker(data_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "version": str(version or ""),
                    "commit": str(commit or ""),
                    "built": bool(built),
                    "at": time.strftime("%Y-%m-%d %H:%M:%S"),
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass


def clear_applied(data_dir: Path) -> None:
    """Drop the pending marker; called once a server boots from the new code."""
    try:
        _applied_marker(data_dir).unlink()
    except OSError:
        pass


def is_update_running(data_dir: Path) -> bool:
    """Return True only while an update worker is actually active.

    ``update_state.json`` can keep ``status: running``/``restarting`` after the
    engine is killed or restarted mid-update, because the worker never gets a
    chance to write a terminal state. The worker holds ``UPDATE_LOCK`` for its
    whole lifetime, so an unlocked lock means the previous run is gone and its
    marker is stale. Clear it so the UI can retry instead of being permanently
    blocked by "更新正在进行中".
    """
    if UPDATE_LOCK.locked():
        return True
    state = _read_state(data_dir)
    if state.get("status") in ("running", "restarting"):
        _write_state(
            data_dir,
            {
                "status": "idle",
                "progress": 0,
                "message": "",
                "error": "",
                "restarting": False,
            },
        )
        return False
    return False


def _append_log(data_dir: Path, message: str) -> None:
    state = _read_state(data_dir)
    logs = list(state.get("logs") or [])
    logs.append(f"[{time.strftime('%H:%M:%S')}] {message}")
    _write_state(data_dir, {"logs": logs[-80:], "message": message})


def _http_download(url: str, target: Path, data_dir: Path) -> None:
    _append_log(data_dir, f"下载 {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "HaoYuan-Updater"})
    with urllib.request.urlopen(req, timeout=120) as response, target.open("wb") as handle:
        content_type = str(response.headers.get("Content-Type") or "").lower()
        if "text/html" in content_type:
            raise RuntimeError("下载源返回 HTML 页面而不是 zip（可能需要登录或触发了反爬）")
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = response.read(1024 * 256)
            if not chunk:
                break
            handle.write(chunk)
            done += len(chunk)
            if total:
                # Keep the download inside the "获取更新包" step (10-38%) so the
                # bar never jumps backwards when extraction begins.
                _write_state(data_dir, {"progress": min(38, 10 + int(done * 28 / total))})


def _valid_archive(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size < 22:
            return False
        if not zipfile.is_zipfile(path):
            return False
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                if name.replace("\\", "/").endswith("api/haoyuan_engine.py"):
                    return True
    except (OSError, zipfile.BadZipFile):
        return False
    return False


def _download_archive_sources(data_dir: Path) -> Path:
    archive = data_dir / "updates" / "hao-yuan-master.zip"
    archive.parent.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    for url in archive_urls():
        try:
            _http_download(url, archive, data_dir)
            if _valid_archive(archive):
                _append_log(data_dir, f"更新包校验通过: {url}")
                return archive
            errors.append(f"{url}: 返回内容不是有效 zip")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{url}: {type(exc).__name__}: {exc}")
        _append_log(data_dir, f"下载源失败，尝试下一个: {url}")
    raise RuntimeError("更新包下载失败: " + " | ".join(errors))


def _npm_build(web_dir: Path, data_dir: Path) -> None:
    if not (web_dir / "package.json").is_file():
        return
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if not npm:
        # Packaged clients may not ship Node. Keep the previous UI so the API
        # update still lands instead of failing the whole update.
        _append_log(data_dir, "未找到 npm，保留现有前端界面")
        return
    _append_log(data_dir, "安装前端依赖")
    install = _run([npm, "ci", "--no-audit", "--no-fund"], cwd=web_dir, timeout=900)
    if not install["ok"]:
        install = _run([npm, "install", "--no-audit", "--no-fund"], cwd=web_dir, timeout=900)
    if not install["ok"]:
        raise RuntimeError(f"npm install 失败: {install['err'] or install['out']}")
    _append_log(data_dir, "构建前端")
    build = _run([npm, "run", "build"], cwd=web_dir, timeout=900)
    if not build["ok"]:
        raise RuntimeError(f"npm run build 失败: {build['err'] or build['out']}")


def _pip_install(api_dir: Path, data_dir: Path) -> None:
    requirements = api_dir / "requirements.txt"
    if not requirements.is_file():
        return
    _append_log(data_dir, "检查后端依赖")
    result = _run(
        [sys.executable, "-m", "pip", "install", "-r", str(requirements)],
        cwd=api_dir,
        timeout=600,
        drop_env={"PIP_CONSTRAINT", "PIP_BUILD_CONSTRAINT"},
    )
    if not result["ok"]:
        _append_log(data_dir, f"后端依赖安装失败（继续）: {result['err'] or result['out']}")


def _extract_archive(archive: Path, target: Path) -> Path:
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as bundle:
        bundle.extractall(target)
    for candidate in [target, *[item for item in target.rglob("*") if item.is_dir()]]:
        if (candidate / "api" / "haoyuan_engine.py").is_file():
            return candidate
    return target


def _runtime_file(data_dir: Path) -> Path:
    return data_dir / "runtime.json"


def _read_runtime(data_dir: Path) -> dict[str, Any]:
    try:
        return json.loads(_runtime_file(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _spawn_restart(
    *,
    data_dir: Path,
    engine: Path,
    web_dist: Path,
    venv: str,
    port: int,
    parent_pid: int,
) -> None:
    runtime = _read_runtime(data_dir)
    if not port:
        port = int(runtime.get("api_port") or 0)
    if not venv:
        venv = str(runtime.get("venv") or "")
    if not parent_pid:
        parent_pid = int(runtime.get("parent_pid") or 0)
    if not web_dist or not Path(web_dist).exists():
        web_dist = Path(runtime.get("web_dist") or "")
    python = sys.executable
    script = data_dir / "updates" / "restart.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "python": python,
        "engine": str(engine),
        "web_dist": str(web_dist),
        "venv": venv,
        "port": int(port),
        "parent_pid": int(parent_pid),
        "data_dir": str(data_dir),
        "service": _env("HAOYUAN_SERVICE_NAME", "haoyuan.service"),
    }
    script.write_text(
        "import json, os, subprocess, sys, time\n"
        "spec = json.loads(" + repr(json.dumps(payload)) + ")\n"
        "time.sleep(1.2)\n"
        "env = os.environ.copy()\n"
        "if spec.get('web_dist'):\n"
        "    env['HAOYUAN_WEB_DIST_DIR'] = spec['web_dist']\n"
        "if os.environ.get('INVOCATION_ID'):\n"
        "    cmd = ['systemctl', 'restart', spec.get('service') or 'haoyuan.service']\n"
        "    subprocess.Popen(cmd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        "    raise SystemExit(0)\n"
        "cmd = [spec['python'], spec['engine'], 'serve', '--restart', '--detach', '--no-open', '--port', str(spec['port'] or 0), '--data-dir', spec['data_dir']]\n"
        "if spec.get('web_dist') and os.path.isfile(os.path.join(spec['web_dist'], 'index.html')):\n"
        "    cmd.append('--no-build-web')\n"
        "if spec.get('venv'):\n"
        "    cmd += ['--venv', spec['venv']]\n"
        "if spec.get('parent_pid'):\n"
        "    cmd += ['--parent-pid', str(spec['parent_pid'])]\n"
        "subprocess.Popen(cmd, env=env, cwd=spec['data_dir'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)\n",
        encoding="utf-8",
    )
    _run([python, str(script)], timeout=5)


def _restart(data_dir: Path, engine: Path, web_dist: Path) -> None:
    runtime = _read_runtime(data_dir)
    _spawn_restart(
        data_dir=data_dir,
        engine=engine,
        web_dist=web_dist,
        venv=str(runtime.get("venv") or ""),
        port=int(runtime.get("api_port") or 0),
        parent_pid=int(runtime.get("parent_pid") or 0),
    )


def apply_update(data_dir: Path, force: bool = False) -> dict[str, Any]:
    """Download/pull the latest Gitee master, build it and restart the engine.

    Runs in a worker thread; the HTTP request returns immediately and the UI
    polls ``update_state.json``. The restart helper is detached so this process
    can be stopped without killing the updater itself.

    ``force`` makes the cloud version authoritative: local uncommitted changes
    (and any local commits) are discarded with ``git reset --hard`` before the
    build/restart, instead of aborting on a dirty working tree.
    """
    if not UPDATE_LOCK.acquire(blocking=False):
        # Another worker owns the lock; never clobber its running state with a
        # "busy" marker (that made the UI show a bogus failure).
        state = _read_state(data_dir)
        if state.get("status") in ("running", "restarting"):
            return state
        return _write_state(data_dir, {"status": "busy", "message": "更新正在进行中"})
    try:
        root = current_root()
        info = _runtime_info(root)
        check = check_update(fetch=info["source"] == "git", data_dir=data_dir)
        if not check["available"]:
            _write_state(
                data_dir,
                {
                    "status": "done",
                    "progress": 100,
                    "current": info,
                    "latest": check["latest"],
                    "message": "当前已是最新版本",
                    "restarting": False,
                },
            )
            return _read_state(data_dir)
        if info["dirty"] and not force:
            raise RuntimeError("工作区有未提交修改，已停止更新。请先提交或备份后再更新。")

        _write_state(
            data_dir,
            {
                "status": "running",
                "progress": 5,
                "message": "准备更新",
                "logs": [],
                "error": "",
                "restarting": False,
                "current": info,
                "latest": check["latest"],
            },
        )
        if info["dirty"] and force:
            _append_log(data_dir, "已确认以云端为准，将放弃本地未提交修改")

        if info["source"] == "git":
            applied = read_applied(data_dir) if check.get("pending_restart") else {}
            already_merged = bool(applied) and applied.get("commit") == _local_commit(root)
            applied_built = bool(applied.get("built")) if already_merged else False
            if already_merged:
                # A previous run already fast-forwarded the checkout then failed
                # during deps/build/restart. Skip the network and finish the job.
                if force and info["dirty"]:
                    discard = _git(root, "reset", "--hard", "HEAD", timeout=120)
                    if not discard["ok"]:
                        raise RuntimeError(f"放弃本地修改失败: {discard['err'] or discard['out']}")
                    _append_log(data_dir, "已放弃本地未提交修改")
                if applied_built:
                    _append_log(data_dir, "检测到已完成构建的更新，跳过依赖安装与前端构建，直接重启")
                    _write_state(data_dir, {"progress": 90, "message": "正在准备重启服务"})
                else:
                    _append_log(data_dir, "检测到已拉取的新代码，跳过拉取，继续构建与重启")
                    _write_state(data_dir, {"progress": 40, "message": "正在安装后端依赖"})
            else:
                _append_log(data_dir, "拉取 Gitee 最新代码（失败自动切换 GitHub）")
                _write_state(data_dir, {"progress": 15, "message": "正在拉取最新代码"})
                ref, fetch = _fetch_ref(root)
                if not ref:
                    raise RuntimeError(
                        "git fetch 失败（Gitee 与 GitHub 均不可用）: "
                        f"{fetch.get('err') or fetch.get('out')}"
                    )
                if ref.startswith("github/"):
                    _append_log(data_dir, "Gitee 不可用，已切换到 GitHub")
                if force:
                    # Cloud is authoritative: throw away local commits and
                    # uncommitted changes instead of only fast-forwarding.
                    # Keep a backup branch so the discarded commits stay reachable.
                    backup = f"haoyuan-update-backup-{time.strftime('%Y%m%d-%H%M%S')}"
                    if _git(root, "branch", "-f", backup, "HEAD", timeout=30)["ok"]:
                        _append_log(data_dir, f"已将当前提交备份到分支 {backup}")
                    applied_ref = _git(root, "reset", "--hard", ref, timeout=120)
                    if not applied_ref["ok"]:
                        raise RuntimeError(f"放弃本地修改失败: {applied_ref['err'] or applied_ref['out']}")
                    _append_log(data_dir, "已按云端版本覆盖本地修改")
                else:
                    merge = _git(root, "merge", "--ff-only", ref, timeout=120)
                    if not merge["ok"]:
                        raise RuntimeError(f"git merge 失败: {merge['err'] or merge['out']}")
                # Code is now on disk but deps/build/restart may still fail. Keep a
                # pending marker so a retry resumes instead of reporting "已是最新".
                _write_applied(
                    data_dir,
                    check["latest"].get("version") or _load_version(root),
                    check["latest"].get("commit") or _local_commit(root),
                    built=False,
                )
                _write_state(data_dir, {"progress": 40, "message": "正在安装后端依赖"})
            skip_build = already_merged and applied_built
            if not skip_build:
                _pip_install(root / "api", data_dir)
                _write_state(data_dir, {"progress": 60, "message": "正在构建前端界面"})
                _npm_build(root / "web", data_dir)
                _write_applied(
                    data_dir,
                    check["latest"].get("version") or _load_version(root),
                    check["latest"].get("commit") or _local_commit(root),
                    built=True,
                )
            _write_state(data_dir, {"progress": 90, "message": "正在准备重启服务"})
            engine = root / "api" / "haoyuan_engine.py"
            web_dist = root / "web" / "dist"
            version = _load_version(root)
            commit = _local_commit(root)
        else:
            staging = data_dir / "updates" / f"engine-{check['latest']['version'] or int(time.time())}"
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
            _write_state(data_dir, {"progress": 10, "message": "正在下载更新包"})
            archive = _download_archive_sources(data_dir)
            _write_state(data_dir, {"progress": 40, "message": "正在解压更新包"})
            _append_log(data_dir, "解压更新包")
            try:
                extracted = _extract_archive(archive, staging)
            except zipfile.BadZipFile as exc:
                raise RuntimeError("更新包不是有效的 zip（下载源异常，请稍后重试）") from exc
            new_api = extracted / "api"
            new_web = extracted / "web"
            if not (new_api / "haoyuan_engine.py").is_file():
                raise RuntimeError("更新包缺少 api/haoyuan_engine.py")
            _write_state(data_dir, {"progress": 40, "message": "正在安装后端依赖"})
            _pip_install(new_api, data_dir)
            _write_state(data_dir, {"progress": 60, "message": "正在构建前端界面"})
            if not (new_web / "dist" / "index.html").is_file():
                _npm_build(new_web, data_dir)
            if not (new_web / "dist" / "index.html").is_file():
                # Keep a working UI if Node/npm is unavailable on this device.
                current_dist = Path(_read_runtime(data_dir).get("web_dist") or "")
                if current_dist.is_dir():
                    shutil.copytree(current_dist, new_web / "dist", dirs_exist_ok=True)
                    _append_log(data_dir, "使用现有前端界面（未构建新界面）")
            _write_state(data_dir, {"progress": 90, "message": "正在准备重启服务"})
            (data_dir / "updates" / "active.json").write_text(
                json.dumps(
                    {
                        "engine": str(new_api / "haoyuan_engine.py"),
                        "web_dist": str(new_web / "dist"),
                        "version": check["latest"]["version"],
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            engine = new_api / "haoyuan_engine.py"
            web_dist = new_web / "dist"
            version = check["latest"]["version"] or _load_version(extracted)
            commit = check["latest"]["commit"]

        _write_state(
            data_dir,
            {
                "status": "restarting",
                "progress": 92,
                "message": "更新完成，正在重启服务",
                "restarting": True,
                "version": version,
                "commit": commit,
            },
        )
        _restart(data_dir, engine, web_dist)
        _write_state(
            data_dir,
            {
                "status": "done",
                "progress": 100,
                "message": "更新完成，服务正在重启",
                "restarting": True,
                "version": version,
                "commit": commit,
            },
        )
        return _read_state(data_dir)
    except Exception as exc:  # noqa: BLE001
        _write_state(
            data_dir,
            {
                "status": "error",
                "progress": 0,
                "message": "更新失败",
                "error": f"{type(exc).__name__}: {exc}",
                "restarting": False,
            },
        )
        return _read_state(data_dir)
    finally:
        UPDATE_LOCK.release()


def restart_service(data_dir: Path) -> dict[str, Any]:
    """Restart the local HaoYuan service without pulling or rebuilding.

    Used after an update has already been staged/built, or when the embedded
    web/desktop client needs the new on-disk code to take effect cheaply.
    """
    if not UPDATE_LOCK.acquire(blocking=False):
        state = _read_state(data_dir)
        return state if state.get("status") in ("running", "restarting") else _write_state(
            data_dir, {"status": "busy", "message": "更新正在进行中"}
        )
    try:
        root = current_root()
        engine = root / "api" / "haoyuan_engine.py"
        web_dist = root / "web" / "dist"
        if not engine.is_file():
            raise RuntimeError("找不到引擎入口 api/haoyuan_engine.py")
        _write_state(
            data_dir,
            {
                "status": "restarting",
                "progress": 95,
                "message": "正在重启服务",
                "restarting": True,
                "error": "",
            },
        )
        _restart(data_dir, engine, web_dist)
        return _write_state(
            data_dir,
            {
                "status": "done",
                "progress": 100,
                "message": "服务正在重启",
                "restarting": True,
            },
        )
    except Exception as exc:  # noqa: BLE001
        return _write_state(
            data_dir,
            {
                "status": "error",
                "progress": 0,
                "message": "重启失败",
                "error": f"{type(exc).__name__}: {exc}",
                "restarting": False,
            },
        )
    finally:
        UPDATE_LOCK.release()
