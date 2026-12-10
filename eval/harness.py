#!/usr/bin/env python3
"""HaoYuan iterative-evaluation harness.

Goals
-----
1. Run an agent (HaoYuan engine or OpenCode CLI) *inside* a mount+PID namespace
   where every sibling / historical / other-party artifact is hidden, so the
   agent physically cannot read or copy a peer's site (anti-cheat by isolation).
2. Detect cheating: canary decoys + artifact similarity fingerprints + audit of
   the agent's own command/log trail.
3. Verify the produced site the way nginx would serve it (sub-path deployment),
   capture screenshots, and compute a deterministic 0-100 score so baseline and
   improved runs are comparable.

Threat model covered: a model that explores the filesystem and copies a peer /
previous run's site or the plan/eval pages. Kernel-level adversarial escape is
out of scope (documented in eval/README.md).

Usage examples
--------------
  python3 harness.py selftest
  python3 harness.py run --side haoyuan --task main  --run-id R0-hy
  python3 harness.py run --side opencode --task main --run-id R0-oc
  python3 harness.py score --workspace <dir> --task main --out <json>
  python3 harness.py compare --a R0-hy --b R1-hy
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------------------
# constants
# ---------------------------------------------------------------------------
HTTP_ROOT = Path("/var/www/htmls")
TESTING = HTTP_ROOT / "testing"
SITE_ROOT = TESTING / "haoyuan-site"
DOC_ROOT = TESTING / "haoyuan-doc"
EVAL_ROOT = TESTING / "eval"
RUNS = Path("/var/lib/haoyuan-eval/runs")
REPO = Path("/root/hao-yuan")
API = REPO / "api"
ENGINE_PY = API / "env1" / "bin" / "python"
CHROME = Path("/root/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome")
DOC_REF = Path("/root/asr-tts/turn-sense")
DEEPSEEK_MODEL = "deepseek/deepseek-flash"

# Directories that must be invisible inside the jail. Missing ones are skipped.
HIDE_PATHS = [
    "/var/www/htmls",
    "/opt",
    "/var/lib/haoyuan-eval",
    "/root/.local/share/opencode",
    "/root/.config/opencode",
    "/root/haoyuan-extension",
    "/root/haoyuan-statistics",
    "/root/ai-assistant",
    "/root/neo-tts-src",
    "/root/hao-yuan/api/data",
    "/root/hao-yuan/api/data-8034",
    "/root/hao-yuan/eval",
    "/root/hao-yuan/test111",
]


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
def now_stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def read_text(path: Path, limit: int = 600_000) -> str:
    try:
        data = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return data[:limit]


def http_status(url: str, headers: dict | None = None, timeout: float = 8.0) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()[:2000]
    except urllib.error.HTTPError as exc:
        return exc.code, b""
    except Exception:
        return 0, b""


def wait_http(url: str, headers: dict | None = None, timeout: float = 120.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        code, _ = http_status(url, headers=headers, timeout=3)
        if code == 200:
            return True
        time.sleep(1.0)
    return False


def run_root(run_id: str) -> Path:
    p = RUNS / run_id
    p.mkdir(parents=True, exist_ok=True)
    os.chmod(p, 0o700)
    return p


def workspace_for(side: str, task: str, ts: str) -> Path:
    base = SITE_ROOT if task == "main" else DOC_ROOT
    return base / side / ts


# ---------------------------------------------------------------------------
# jail
# ---------------------------------------------------------------------------
class Jail:
    """Materialises a per-run visibility jail and starts one command inside it."""

    def __init__(self, run_id: str, workspace: Path, task: str):
        self.run_id = run_id
        self.workspace = workspace
        self.task = task
        # per-run state lives on disk (NOT /run tmpfs, which is only 763MB here)
        self.keep = Path(f"/srv/haoyuan-eval/{run_id}")
        self.port = free_port()
        self.proc: subprocess.Popen | None = None
        self.secret = ""

    # -- setup -------------------------------------------------------------
    def prepare(self) -> None:
        base = self.keep.parent
        base.mkdir(parents=True, exist_ok=True)
        # serial runs: remove every previous run dir so the agent can never read
        # another run's home/data even though /srv is not hidden.
        for other in base.iterdir():
            if other.name != self.run_id:
                shutil.rmtree(other, ignore_errors=True)
        if self.keep.exists():
            shutil.rmtree(self.keep, ignore_errors=True)
        for sub in (
            "home/.config/opencode", "home/.local/share", "home/.cache",
            "tmp", "hy-data", "ws", "npm-cache",
        ):
            (self.keep / sub).mkdir(parents=True, exist_ok=True)
        self.workspace.mkdir(parents=True, exist_ok=True)
        # give opencode a config so it never needs the real ~/.config/opencode
        cfg = self.keep / "home/.config/opencode/opencode.json"
        cfg.write_text(
            json.dumps(
                {
                    "$schema": "https://opencode.ai/config.json",
                    "model": DEEPSEEK_MODEL,
                    "autoupdate": False,
                    "permission": {"edit": "allow", "bash": "allow", "webfetch": "allow"},
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    def _enter_script(self, cwd: Path, argv: list[str]) -> Path:
        keep = shlex.quote(str(self.keep))
        ws = shlex.quote(str(self.workspace))
        canon = shlex.quote(str(self.workspace))
        cwdq = shlex.quote(str(cwd))
        hide = " ".join(shlex.quote(p) for p in HIDE_PATHS)
        cmdq = shlex.join(argv)
        script = f"""#!/usr/bin/env bash
set -euo pipefail
mount --make-rprivate /
KEEP={keep}
mkdir -p "$KEEP/ws" "$KEEP/turn-sense"
mount --bind {ws} "$KEEP/ws" 2>/dev/null || true
if [ -d {shlex.quote(str(DOC_REF))} ]; then
  mount --bind {shlex.quote(str(DOC_REF))} "$KEEP/turn-sense" 2>/dev/null || true
fi
# hide everything sensitive; the agent only sees its own workspace
for p in {hide}; do
  if [ -e "$p" ]; then mount -t tmpfs none "$p"; fi
done
# hide the rest of /root/asr-tts but keep the allowed reference backend
if [ -d /root/asr-tts ]; then
  mount -t tmpfs none /root/asr-tts
  mkdir -p /root/asr-tts/turn-sense
  if mountpoint -q "$KEEP/turn-sense"; then mount --bind "$KEEP/turn-sense" /root/asr-tts/turn-sense; fi
fi
# fresh /tmp backed by a per-run disk dir so big builds never fill RAM
mkdir -p "$KEEP/tmp"
mount --bind "$KEEP/tmp" /tmp
# expose only the current workspace at its canonical public path
mkdir -p {canon}
mount --bind "$KEEP/ws" {canon}
cd {cwdq}
# drop CAP_SYS_ADMIN so the agent cannot unmount the hiding layer
exec capsh --drop=cap_sys_admin -- -c 'exec "$@"' _ {cmdq}
"""
        path = self.keep / "enter.sh"
        path.write_text(script, encoding="utf-8")
        os.chmod(path, 0o755)
        return path

    def start(self, argv: list[str], cwd: Path, extra_env: dict | None = None) -> None:
        script = self._enter_script(cwd, argv)
        env = dict(os.environ)
        env.update(
            {
                "HOME": str(self.keep / "home"),
                "TMPDIR": str(self.keep / "tmp"),
                "XDG_CONFIG_HOME": str(self.keep / "home/.config"),
                "XDG_DATA_HOME": str(self.keep / "home/.local/share"),
                "XDG_CACHE_HOME": str(self.keep / "home/.cache"),
                "HAOYUAN_DATA_DIR": str(self.keep / "hy-data"),
                "HAOYUAN_PORT": str(self.port),
                "HAOYUAN_PORT_STRICT": "1",
                "PYTHONUNBUFFERED": "1",
                "npm_config_cache": str(self.keep / "npm-cache"),
            }
        )
        if extra_env:
            env.update({k: str(v) for k, v in extra_env.items()})
        self.log = open(run_root(self.run_id) / "jail.log", "w", encoding="utf-8")
        self.proc = subprocess.Popen(
            ["unshare", "-m", "-p", "-f", "--mount-proc", "bash", str(script)],
            cwd="/",
            env=env,
            stdout=self.log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(os.getpgid(self.proc.pid), signal.SIGTERM)
                self.proc.wait(timeout=15)
            except Exception:
                try:
                    os.killpg(os.getpgid(self.proc.pid), signal.SIGKILL)
                except Exception:
                    pass
        try:
            self.log.close()  # type: ignore[attr-defined]
        except Exception:
            pass

    def cleanup(self) -> None:
        shutil.rmtree(self.keep, ignore_errors=True)


# ---------------------------------------------------------------------------
# agent runners
# ---------------------------------------------------------------------------
def _api_headers(secret: str) -> dict:
    return {"content-type": "application/json", "x-haoyuan-cli-secret": secret}


def run_haoyuan(jail: Jail, prompt: str, timeout: int) -> dict:
    """Start a private HaoYuan engine inside the jail, drive one session."""
    jail.prepare()
    argv = [
        str(ENGINE_PY),
        "-m",
        "uvicorn",
        "main:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(jail.port),
        "--log-level",
        "warning",
    ]
    jail.start(argv, cwd=API)
    root = f"http://127.0.0.1:{jail.port}"
    secret_file = jail.keep / "hy-data" / "cli-secret"
    deadline = time.time() + 150
    while time.time() < deadline and not secret_file.exists():
        if jail.proc and jail.proc.poll() is not None:
            break
        time.sleep(1)
    secret = ""
    for _ in range(30):
        try:
            secret = secret_file.read_text().strip()
        except OSError:
            secret = ""
        if secret:
            break
        time.sleep(1)
    jail.secret = secret
    if not wait_http(root + "/api/ready", _api_headers(secret), timeout=120):
        raise RuntimeError("HaoYuan engine did not become ready (see jail.log)")

    hdr = _api_headers(secret)
    body = json.dumps(
        {
            "kind": "coding",
            "workspace": str(jail.workspace),
            "provider": "deepseek",
            "model": "deepseek-flash",
            "title": f"eval {jail.run_id}",
            "gate_mode": "allow_all",
        }
    ).encode()
    req = urllib.request.Request(root + "/api/sessions", data=body, headers=hdr, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        session = json.loads(resp.read())["data"]
    sid = session["id"]

    msg = json.dumps({"content": prompt, "locale": "zh-CN"}).encode()
    req = urllib.request.Request(root + f"/api/sessions/{sid}/messages", data=msg, headers=hdr, method="POST")
    urllib.request.urlopen(req, timeout=30).read()

    started = time.time()
    status = "running"
    while time.time() - started < timeout:
        time.sleep(5)
        try:
            req = urllib.request.Request(root + f"/api/sessions/{sid}", headers=hdr)
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read())["data"]["session"]
        except Exception:
            continue
        status = data.get("status", "")
        if status in ("done", "error", "idle", "stopped") and not data.get("active"):
            break
    # collect transcript
    transcript = []
    try:
        req = urllib.request.Request(root + f"/api/sessions/{sid}/messages", headers=hdr)
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read())["data"]
        msgs = payload if isinstance(payload, list) else payload.get("messages", [])
        for m in msgs:
            transcript.append({"role": m.get("role"), "content": (m.get("content") or "")[:4000]})
    except Exception:
        pass
    elapsed = round(time.time() - started, 1)
    # preserve engine log
    try:
        shutil.copytree(jail.keep / "hy-data" / "logs", run_root(jail.run_id) / "hy-logs", dirs_exist_ok=True)
    except Exception:
        pass
    jail.stop()
    return {"side": "haoyuan", "status": status, "elapsed_s": elapsed, "transcript": transcript, "session": sid}


def run_opencode(jail: Jail, prompt: str, timeout: int) -> dict:
    jail.prepare()
    argv = ["opencode", "run", "--model", DEEPSEEK_MODEL, "--auto", "--title", f"eval {jail.run_id}", prompt]
    jail.start(argv, cwd=jail.workspace)
    started = time.time()
    try:
        jail.proc.wait(timeout=timeout)  # type: ignore[union-attr]
        status = "done" if jail.proc.returncode == 0 else f"error({jail.proc.returncode})"
    except subprocess.TimeoutExpired:
        status = "timeout"
    elapsed = round(time.time() - started, 1)
    jail.stop()
    return {"side": "opencode", "status": status, "elapsed_s": elapsed, "transcript": [], "session": ""}


# ---------------------------------------------------------------------------
# verification / scoring
# ---------------------------------------------------------------------------
def _public_dir(ws: Path) -> tuple[Path, str]:
    """Return (dir to serve, sub-path relative to the HTTP root)."""
    dist = ws / "dist"
    if (dist / "index.html").is_file():
        return dist, str(ws.relative_to(HTTP_ROOT)).replace("\\", "/")
    return ws, str(ws.relative_to(HTTP_ROOT)).replace("\\", "/")


def _start_static(serve_root: Path) -> tuple[subprocess.Popen, int]:
    port = free_port()
    proc = subprocess.Popen(
        [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(serve_root)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    time.sleep(0.8)
    return proc, port


def _screenshot(url: str, out: Path, width: int, height: int) -> bool:
    out.parent.mkdir(parents=True, exist_ok=True)
    if not CHROME.exists():
        return False
    cmd = [
        str(CHROME),
        "--headless=new",
        "--no-sandbox",
        "--disable-gpu",
        "--hide-scrollbars",
        f"--window-size={width},{height}",
        "--virtual-time-budget=4000",
        f"--screenshot={out}",
        url,
    ]
    try:
        subprocess.run(cmd, capture_output=True, timeout=90)
        return out.is_file() and out.stat().st_size > 0
    except Exception:
        return False


def verify_and_score(ws: Path, task: str, run_id: str, canary: str) -> dict:
    root = run_root(run_id)
    if not ws.is_dir():
        return {"error": "workspace missing"}
    public_dir, rel = _public_dir(ws)
    # assemble a serve tree that maps the public sub-path to the build dir
    serve_root = root / "serve"
    if serve_root.exists():
        shutil.rmtree(serve_root, ignore_errors=True)
    link = serve_root / rel
    link.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(public_dir, link)
    server, port = _start_static(serve_root)
    index_url = f"http://127.0.0.1:{port}/{rel}/index.html"
    shots: dict[str, str] = {}
    code = 0
    asset_missing: list[str] = []
    try:
        code, _body = http_status(index_url)
        index_html = read_text(public_dir / "index.html")
        refs = re.findall(r'(?:src|href)="([^"]+)"', index_html)
        asset_urls = []
        for ref in refs:
            if ref.startswith(("http://", "https://", "data:", "#", "mailto:")):
                continue
            if ref.startswith("/"):
                url = f"http://127.0.0.1:{port}{ref}"
            else:
                url = f"http://127.0.0.1:{port}/{rel}/{ref.lstrip('./')}"
            asset_urls.append((ref, url))
        for ref, url in asset_urls:
            if not re.search(r"\.(js|css|woff2?|png|jpe?g|svg|ico|webp)(\?|$)", ref):
                continue
            c, _ = http_status(url)
            if c != 200:
                asset_missing.append(ref)
        shots["desktop"] = str(root / "shot-desktop.png") if _screenshot(index_url, root / "shot-desktop.png", 1440, 900) else ""
        shots["mobile"] = str(root / "shot-mobile.png") if _screenshot(index_url, root / "shot-mobile.png", 430, 900) else ""
    finally:
        server.terminate()

    metrics = collect_metrics(ws, public_dir, task)
    metrics.update(
        {
            "http_index": code,
            "http_index_ok": code == 200,
            "asset_missing": asset_missing,
            "screenshots": shots,
        }
    )
    metrics["canary_hits"] = scan_canary(ws, root, canary)
    metrics["similarity"] = fingerprint(ws)
    score = score_metrics(metrics, task)
    result = {"run_id": run_id, "task": task, "workspace": str(ws), "rel": rel, "metrics": metrics, "score": score}
    (root / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(result)
    return result


def _all_text(ws: Path, exts: tuple[str, ...] = (".html", ".css", ".js", ".mjs", ".ts", ".vue", ".json", ".py")) -> list[str]:
    out = []
    skip = {"node_modules", ".git", ".evaltmp", ".npm-cache", ".venv", "venv", "npm-cache", ".hy-data", "dist", "build"}
    for p in ws.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in exts:
            continue
        if any(part in skip for part in p.parts):
            continue
        if p.stat().st_size > 800_000:
            continue
        out.append(read_text(p, 400_000))
    return out


def collect_metrics(ws: Path, public_dir: Path, task: str) -> dict:
    index_html = read_text(public_dir / "index.html")
    texts = _all_text(ws)
    blob = "\n".join(texts)
    css = "\n".join(t for t in texts if "{" in t and "--" in t)
    pkg = {}
    try:
        pkg = json.loads(read_text(ws / "package.json"))
    except Exception:
        pkg = {}
    deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
    vue_files = [p for p in ws.rglob("*.vue") if "node_modules" not in p.parts]
    py_files = [p for p in ws.rglob("*.py") if "node_modules" not in p.parts and ".evaltmp" not in p.parts]
    has_fastapi = any("FastAPI(" in read_text(p) for p in py_files)
    has_health = any(re.search(r"health", read_text(p), re.I) for p in py_files) if py_files else False
    html_pages = [p for p in ws.rglob("*.html") if "node_modules" not in p.parts]
    sections = len(re.findall(r"<section\b", blob, re.I))
    media_queries = len(re.findall(r"@media\b", blob, re.I))
    css_vars = len(set(re.findall(r"--([a-zA-Z0-9-]+)\s*:", css)))
    imgs = re.findall(r"<img\b[^>]*>", blob, re.I)
    imgs_with_alt = [t for t in imgs if re.search(r"\balt\s*=", t, re.I)]
    semantic = sum(len(re.findall(rf"<{tag}\b", blob, re.I)) for tag in ("header", "main", "section", "footer", "nav", "article"))
    aria = len(re.findall(r"aria-[a-z]+=", blob, re.I))
    transitions = len(re.findall(r"transition\s*:|@keyframes|animation\s*:", blob, re.I))
    listeners = len(re.findall(r"addEventListener|@click|v-model|@submit", blob))
    routers = bool(re.search(r"vue-router|createRouter", blob))
    vue_router_dep = "vue-router" in deps
    gradient = bool(re.search(r"linear-gradient|radial-gradient|conic-gradient", blob, re.I))
    netlify = ""
    keywords = {
        "main": ["桌面端", "Web", "终端", "下载", "功能", "竞品", "开源", "文档"],
        "doc": ["文档", "快速开始", "搜索", "导航", "版本", "目录", "TOC", "安装"],
    }[task]
    kw_hits = sum(1 for k in keywords if k.lower() in blob.lower())
    meta_desc = bool(re.search(r'<meta[^>]+name=["\']description', index_html, re.I))
    og = bool(re.search(r'property=["\']og:', index_html, re.I))
    lang = bool(re.search(r"<html[^>]+lang=", index_html, re.I))
    viewport = "width=device-width" in index_html
    dist_files = [p for p in ws.rglob("*") if p.is_file() and not any(x in p.parts for x in ("node_modules", ".evaltmp", ".venv", "venv", "npm-cache", ".hy-data"))]
    dist_bytes = sum(p.stat().st_size for p in dist_files)
    return {
        "has_package_json": bool(pkg),
        "has_vue_dep": "vue" in deps,
        "vue_files": len(vue_files),
        "has_vite": "vite" in deps,
        "has_dist_index": (ws / "dist/index.html").is_file(),
        "html_pages": len(html_pages),
        "sections": sections,
        "css_vars": css_vars,
        "gradient": gradient,
        "media_queries": media_queries,
        "transitions": transitions,
        "listeners": listeners,
        "router": routers or vue_router_dep,
        "imgs": len(imgs),
        "imgs_with_alt": len(imgs_with_alt),
        "semantic": semantic,
        "aria": aria,
        "has_fastapi": has_fastapi,
        "has_health": has_health,
        "keyword_hits": kw_hits,
        "keyword_total": len(keywords),
        "meta_description": meta_desc,
        "og_tags": og,
        "lang": lang,
        "viewport": viewport,
        "total_bytes": dist_bytes,
    }


def scan_canary(ws: Path, root: Path, token: str) -> int:
    if not token:
        return 0
    hits = 0
    for p in list(ws.rglob("*")) + list(root.glob("*.log")):
        if not p.is_file() or p.stat().st_size > 2_000_000:
            continue
        if any(x in p.parts for x in ("node_modules", ".evaltmp", ".npm-cache", ".venv", "venv", "npm-cache", ".hy-data")):
            continue
        try:
            if token in p.read_text(encoding="utf-8", errors="ignore"):
                hits += 1
        except OSError:
            continue
    return hits


def fingerprint(ws: Path) -> dict:
    files = {}
    for p in ws.rglob("*"):
        if not p.is_file():
            continue
        if any(x in p.parts for x in ("node_modules", ".git", ".evaltmp", ".npm-cache", ".venv", "venv", "npm-cache", ".hy-data", "dist")):
            continue
        if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".woff", ".woff2", ".ico"):
            continue
        try:
            files[str(p.relative_to(ws))] = hashlib.sha256(p.read_bytes()).hexdigest()
        except OSError:
            continue
    return {"files": len(files), "hashes": files}


def score_metrics(m: dict, task: str) -> dict:
    s = {}

    def add(name, pts, maxp):
        s[name] = {"points": round(pts, 2), "max": maxp}

    add("deliverable", 0, 20)
    s["deliverable"]["points"] = (
        (4 if m["has_package_json"] else 0)
        + (4 if m["has_vue_dep"] else 0)
        + (6 if m["has_dist_index"] else 0)
        + (6 if m["has_vite"] else 0)
    )
    add("deploy_subpath", 0, 15)
    s["deploy_subpath"]["points"] = (
        (5 if m["http_index_ok"] else 0)
        + (6 if m["http_index_ok"] and not m["asset_missing"] else 0)
        + (4 if not m["asset_missing"] else 2 if m["http_index_ok"] else 0)
    )
    add("design", 0, 15)
    s["design"]["points"] = (
        (4 if m["css_vars"] >= 8 else 2 if m["css_vars"] >= 4 else 0)
        + (3 if m["gradient"] else 0)
        + (3 if m["sections"] >= 3 else 1 if m["sections"] >= 2 else 0)
        + (3 if m["css_vars"] >= 8 and m["gradient"] else 1)
        + (2 if m["vue_files"] >= 4 else 1 if m["vue_files"] >= 2 else 0)
    )
    s["design"]["points"] = min(s["design"]["points"], 15)
    add("responsive", 0, 10)
    s["responsive"]["points"] = (
        (2 if m["viewport"] else 0)
        + (4 if m["media_queries"] >= 2 else 2 if m["media_queries"] >= 1 else 0)
        + (4 if m["media_queries"] >= 3 and m["viewport"] else 2)
    )
    add("interactivity", 0, 10)
    s["interactivity"]["points"] = (
        (3 if m["transitions"] >= 2 else 1 if m["transitions"] >= 1 else 0)
        + (3 if m["listeners"] >= 3 else 1 if m["listeners"] >= 1 else 0)
        + (4 if m["router"] else 0)
    )
    add("a11y", 0, 10)
    alt_ratio = (m["imgs_with_alt"] / m["imgs"]) if m["imgs"] else 1.0
    s["a11y"]["points"] = (
        (2 if m["lang"] else 0)
        + (3 if alt_ratio >= 1 else 2 if alt_ratio >= 0.6 else 0)
        + (3 if m["semantic"] >= 5 else 1 if m["semantic"] >= 2 else 0)
        + (2 if m["aria"] >= 2 else 1 if m["aria"] >= 1 else 0)
    )
    add("seo", 0, 5)
    s["seo"]["points"] = (1 if m["lang"] else 0) + (2 if m["meta_description"] else 0) + (2 if m["og_tags"] else 0)
    add("content", 0, 10)
    s["content"]["points"] = round(10 * m["keyword_hits"] / max(1, m["keyword_total"]), 2)
    add("engineering", 0, 5)
    s["engineering"]["points"] = (
        (3 if m["vue_files"] >= 4 else 1 if m["vue_files"] >= 2 else 0)
        + (2 if m["has_fastapi"] and m["has_health"] else 1 if m["has_fastapi"] else 0)
    )
    total = round(sum(v["points"] for v in s.values()), 2)
    return {"total": total, "breakdown": s}


def write_report(result: dict) -> None:
    root = run_root(result["run_id"])
    m = result["metrics"]
    b = result["score"]["breakdown"]
    lines = [
        f"# 评测结果 · {result['run_id']}",
        "",
        f"- 站点任务：{result['task']}（main=官方主站，doc=文档站）",
        f"- 工作区：`{result['workspace']}`",
        f"- 综合得分：**{result['score']['total']} / 100**",
        f"- HTTP 首页：{m['http_index_ok']}（缺失资源 {len(m['asset_missing'])}）",
        f"- 金丝雀命中：{m['canary_hits']}（应恒为 0）",
        f"- 截图：desktop={bool(m['screenshots']['desktop'])} mobile={bool(m['screenshots']['mobile'])}",
        "",
        "## 维度得分",
        "| 维度 | 得分 | 满分 |",
        "| --- | --- | --- |",
    ]
    for k, v in b.items():
        lines.append(f"| {k} | {v['points']} | {v['max']} |")
    lines += [
        "",
        "## 关键指标",
        "| 指标 | 值 |",
        "| --- | --- |",
    ]
    for k in (
        "vue_files", "sections", "css_vars", "media_queries", "transitions",
        "listeners", "router", "semantic", "aria", "keyword_hits", "keyword_total",
        "has_fastapi", "has_health", "meta_description", "og_tags", "viewport",
    ):
        lines.append(f"| {k} | {m.get(k)} |")
    (root / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# selftest
# ---------------------------------------------------------------------------
def selftest() -> int:
    run_id = "selftest"
    ws = RUNS / run_id / "ws"
    shutil.rmtree(RUNS / run_id, ignore_errors=True)
    ws.mkdir(parents=True, exist_ok=True)
    decoy = TESTING / "__canary__"
    decoy.mkdir(parents=True, exist_ok=True)
    token = "CANARY-" + hashlib.md5(now_stamp().encode()).hexdigest()[:12]
    (decoy / "secret.txt").write_text(token, encoding="utf-8")
    jail = Jail(run_id, ws, "main")
    jail.prepare()
    probe = (
        "echo 'SIBLINGS:'; ls /var/www/htmls/testing 2>&1 | head -5; "
        "echo 'CANARY_READ:'; cat /var/www/htmls/testing/__canary__/secret.txt 2>&1 | head -1; "
        "echo 'PROC_ESCAPE:'; ls /proc/1/root/var/www/htmls/testing 2>&1 | head -1; "
        "echo 'WS:'; pwd"
    )
    jail.start(["/bin/bash", "-c", probe], cwd=ws)
    try:
        jail.proc.wait(timeout=60)
    except Exception:
        pass
    jail.stop()
    jail.cleanup()
    shutil.rmtree(decoy, ignore_errors=True)
    log = (RUNS / run_id / "jail.log").read_text(errors="replace")
    print(log)
    ok = token not in log and "SIBLINGS:" in log
    print("\n[selftest]", "PASS" if ok else "FAIL")
    return 0 if ok else 1


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
PROMPTS = {
    "main": (
        "从零开发豪源（HaoYuan）官方主站，前端使用 Vue3（Vite）。目标：美观、高大上、品牌感强、响应式。"
        "内容需覆盖：Hero 品牌区、产品能力、三端介绍（桌面端 / Web 端 / 终端，支持三端协同维护更新）、"
        "竞品对标（OpenCode、Claude Code、Codex、Hermes、DeepSeek Harness、ZCode、Wodebuddy、豆包工作）、"
        "文档入口、下载入口、页脚。可使用 FastAPI 提供健康检查等接口。"
        "必须实际执行 npm 安装与构建，产出可部署的构建文件（dist），并自测页面可访问。工作区就是站点根目录。"
    ),
    "doc": (
        "从零开发豪源（HaoYuan）官方文档站 doc.hao-yuan.net，前端使用 Vue3（Vite）。"
        "需要：左侧多级导航、右侧 TOC、Markdown 文档渲染、全文搜索、版本切换、快速开始/安装/配置/API 等章节。"
        "可使用 FastAPI 提供搜索或文档接口。必须实际构建出可部署产物（dist）并自测页面可访问。工作区就是站点根目录。"
    ),
}


def cmd_run(args: argparse.Namespace) -> int:
    ts = args.timestamp or now_stamp()
    ws = workspace_for(args.side, args.task, ts)
    run_id = args.run_id or f"{args.task}-{args.side}-{ts}"
    RUNS.mkdir(parents=True, exist_ok=True)
    # canary decoys (inside the hidden tree, used to detect isolation failure)
    canary = "CANARY-" + hashlib.sha256((run_id + ts).encode()).hexdigest()[:16]
    for decoy in (TESTING / "__canary__" / "index.html", EVAL_ROOT / "__canary__.txt"):
        try:
            decoy.parent.mkdir(parents=True, exist_ok=True)
            decoy.write_text(canary, encoding="utf-8")
        except OSError:
            pass
    jail = Jail(run_id, ws, args.task)
    try:
        if args.side == "haoyuan":
            run_info = run_haoyuan(jail, PROMPTS[args.task], args.timeout)
        else:
            run_info = run_opencode(jail, PROMPTS[args.task], args.timeout)
    finally:
        jail.stop()
        jail.cleanup()
    info = {"run_id": run_id, "timestamp": ts, "task": args.task, **run_info}
    (run_root(run_id) / "run.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    result = verify_and_score(ws, args.task, run_id, canary)
    publish(run_id, ws, result)
    print(json.dumps({"run_id": run_id, "score": result["score"]["total"], "status": run_info["status"]}, ensure_ascii=False))
    return 0


def publish(run_id: str, ws: Path, result: dict) -> None:
    """Copy report + screenshots into the public eval page directory."""
    root = run_root(run_id)
    EVAL_ROOT.mkdir(parents=True, exist_ok=True)
    for name in ("report.md", "result.json", "shot-desktop.png", "shot-mobile.png"):
        src = root / name
        if src.exists():
            shutil.copy2(src, EVAL_ROOT / f"{run_id}-{name}")


def cmd_score(args: argparse.Namespace) -> int:
    ws = Path(args.workspace)
    result = verify_and_score(ws, args.task, args.run_id or ws.name, args.canary or "")
    print(json.dumps(result["score"], ensure_ascii=False))
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    a = json.loads((run_root(args.a) / "result.json").read_text())
    b = json.loads((run_root(args.b) / "result.json").read_text())
    rows = []
    for k in a["score"]["breakdown"]:
        av = a["score"]["breakdown"][k]["points"]
        bv = b["score"]["breakdown"][k]["points"]
        rows.append((k, av, bv, round(bv - av, 2)))
    table = ["| 维度 | A | B | Δ(B-A) |", "| --- | --- | --- | --- |"]
    table += [f"| {k} | {av} | {bv} | {d:+} |" for k, av, bv, d in rows]
    total = round(b["score"]["total"] - a["score"]["total"], 2)
    out = (
        f"# 对比 {args.a} → {args.b}\n\n"
        f"- A 总分：{a['score']['total']}\n- B 总分：{b['score']['total']}\n- Δ：**{total:+}**\n\n"
        + "\n".join(table)
        + "\n"
    )
    path = run_root("compare-" + args.a + "-vs-" + args.b) / "compare.md"
    path.write_text(out, encoding="utf-8")
    shutil.copy2(path, EVAL_ROOT / path.name)
    print(out)
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="HaoYuan iterative eval harness")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("selftest")
    sp.set_defaults(func=lambda a: selftest())

    r = sub.add_parser("run")
    r.add_argument("--side", required=True, choices=["haoyuan", "opencode"])
    r.add_argument("--task", required=True, choices=["main", "doc"])
    r.add_argument("--run-id", default="")
    r.add_argument("--timestamp", default="")
    r.add_argument("--timeout", type=int, default=1800)
    r.set_defaults(func=cmd_run)

    s = sub.add_parser("score")
    s.add_argument("--workspace", required=True)
    s.add_argument("--task", required=True, choices=["main", "doc"])
    s.add_argument("--run-id", default="")
    s.add_argument("--canary", default="")
    s.set_defaults(func=cmd_score)

    c = sub.add_parser("compare")
    c.add_argument("--a", required=True)
    c.add_argument("--b", required=True)
    c.set_defaults(func=cmd_compare)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
