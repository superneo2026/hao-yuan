"""Headless-Chrome render probe over the DevTools protocol (no Playwright needed).

Why this exists: ``web_screenshot`` used Chrome's ``--screenshot`` CLI, which does
not wait for an SPA to mount and blocks ES modules on ``file://`` — a Vite build
produced a 5.8 KB blank white PNG and a text-only model had no signal that the
page was empty. This probe navigates the page, lets scripts run, scrolls through
the document (so IntersectionObserver reveals fire), and reports what is actually
visible: hidden text blocks, script/console errors, section visibility and text
coverage.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
from websockets.asyncio.client import connect as ws_connect

_DIAGNOSTIC_JS = r"""
(async () => {
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const norm = (s) => (s || '').replace(/\s+/g, '');
  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'HEAD', 'META', 'LINK', 'TITLE']);
  const rendered = (el) => {
    let node = el;
    while (node && node.nodeType === 1) {
      const st = getComputedStyle(node);
      if (st.display === 'none' || st.visibility === 'hidden' || st.visibility === 'collapse') return false;
      const r = node.getBoundingClientRect();
      if (r.width <= 1 || r.height <= 1) return false;
      const op = parseFloat(st.opacity);
      if (!Number.isNaN(op) && op < 0.05) return false;
      node = node.parentElement;
    }
    return true;
  };
  const doc = document.documentElement;
  const height = Math.max(doc.scrollHeight, document.body ? document.body.scrollHeight : 0);
  const step = Math.max(240, Math.floor(window.innerHeight * 0.75));
  for (let y = 0; y <= height; y += step) {
    window.scrollTo(0, y);
    await sleep(70);
  }
  window.scrollTo(0, 0);
  await sleep(120);

  const hiddenSamples = [];
  let hiddenCount = 0;
  for (const el of Array.from(document.querySelectorAll('body *'))) {
    if (SKIP.has(el.tagName)) continue;
    const text = norm(el.textContent || '');
    if (text.length < 24) continue;
    let childText = 0;
    for (const child of Array.from(el.children)) {
      if (!SKIP.has(child.tagName)) childText += norm(child.textContent || '').length;
    }
    if (el.children.length > 0 && childText >= text.length * 0.9) continue;
    if (rendered(el)) continue;
    hiddenCount += 1;
    if (hiddenSamples.length < 10) {
      // Report the ancestor that actually hides the block (opacity/visibility), so
      // the sample names the gating class (e.g. div.section-head.reveal).
      let blocker = el;
      let p = el;
      while (p && p !== document.body) {
        const st = getComputedStyle(p);
        const r = p.getBoundingClientRect();
        const op = parseFloat(st.opacity);
        if (st.display === 'none' || st.visibility === 'hidden' || st.visibility === 'collapse'
            || r.width <= 1 || r.height <= 1 || (!Number.isNaN(op) && op < 0.05)) {
          blocker = p;
          break;
        }
        p = p.parentElement;
      }
      let named = blocker;
      let probeUp = blocker;
      for (let i = 0; i < 2 && probeUp; i += 1, probeUp = probeUp.parentElement) {
        const className = typeof probeUp.className === 'string' ? probeUp.className.trim() : '';
        if (probeUp.id || className) { named = probeUp; break; }
      }
      let selector = named.tagName.toLowerCase();
      if (named.id) selector += '#' + named.id;
      const cls = typeof named.className === 'string'
        ? named.className.trim().split(/\s+/).filter(Boolean).slice(0, 3)
        : [];
      if (cls.length) selector += '.' + cls.join('.');
      const bst = getComputedStyle(blocker);
      hiddenSamples.push({
        selector: selector,
        chars: text.length,
        text: text.slice(0, 60),
        opacity: bst.opacity,
        visibility: bst.visibility,
      });
    }
  }
  const sections = Array.from(document.querySelectorAll('section, body > div[id], main > div[id]'))
    .slice(0, 40)
    .map((s) => {
      const r = s.getBoundingClientRect();
      return {
        id: s.id || '',
        tag: s.tagName.toLowerCase(),
        height: Math.round(r.height),
        rendered: rendered(s),
        chars: norm(s.textContent || '').length,
      };
    });
  const root = document.getElementById('app') || document.body;
  const visibleChars = norm(document.body ? document.body.innerText : '').length;
  return {
    ok: true,
    title: document.title || '',
    ready_state: document.readyState,
    scroll_height: Math.round(height),
    viewport: { width: window.innerWidth, height: window.innerHeight },
    visible_chars: visibleChars,
    root_chars: norm((root && root.textContent) || '').length,
    root_children: root ? root.children.length : 0,
    hidden_text_blocks: hiddenCount,
    hidden_samples: hiddenSamples,
    sections: sections,
  };
})()
"""


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _kill_tree(proc: subprocess.Popen | None) -> None:
    if proc is None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=10,
            )
        else:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
    except Exception:
        pass


class _CDP:
    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.next_id = 0
        self.pending: dict[int, asyncio.Future] = {}
        self.events: list[dict[str, Any]] = []
        self.reader = asyncio.create_task(self._read())

    async def _read(self) -> None:
        try:
            async for raw in self.ws:
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if "id" in msg:
                    fut = self.pending.pop(msg["id"], None)
                    if fut is not None and not fut.done():
                        fut.set_result(msg)
                else:
                    self.events.append(msg)
        except Exception:
            pass

    async def call(self, method: str, params: dict[str, Any] | None = None, timeout: float = 20.0) -> dict[str, Any]:
        self.next_id += 1
        call_id = self.next_id
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self.pending[call_id] = fut
        await self.ws.send(json.dumps({"id": call_id, "method": method, "params": params or {}}))
        try:
            msg = await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError:
            self.pending.pop(call_id, None)
            raise
        if "error" in msg:
            raise RuntimeError(f"{method}: {msg['error'].get('message') or msg['error']}")
        return msg.get("result") or {}

    async def evaluate(self, expression: str, *, await_promise: bool = False, timeout: float = 30.0) -> Any:
        result = await self.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": await_promise,
            },
            timeout=timeout,
        )
        if result.get("exceptionDetails"):
            details = result["exceptionDetails"]
            text = (details.get("exception") or {}).get("description") or details.get("text") or "evaluate failed"
            raise RuntimeError(str(text)[:300])
        return (result.get("result") or {}).get("value")

    async def close(self) -> None:
        try:
            self.reader.cancel()
        except Exception:
            pass
        try:
            await self.ws.close()
        except Exception:
            pass


def _is_favicon(url: str) -> bool:
    lowered = (url or "").lower().split("?")[0]
    return lowered.endswith("/favicon.ico") or lowered.endswith("favicon.ico")


def _collect_errors(cdp: _CDP) -> tuple[list[str], list[str], list[dict[str, Any]], int]:
    script_errors: list[str] = []
    console_errors: list[str] = []
    failed_requests: list[dict[str, Any]] = []
    document_status = 0
    for event in cdp.events:
        method = event.get("method")
        params = event.get("params") or {}
        if method == "Runtime.exceptionThrown":
            details = params.get("exceptionDetails") or {}
            message = (details.get("exception") or {}).get("description") or details.get("text") or "exception"
            script_errors.append(str(message).splitlines()[0][:240])
        elif method == "Runtime.consoleAPICalled" and params.get("type") in ("error", "assert"):
            parts = []
            for arg in params.get("args") or []:
                value = arg.get("value") if isinstance(arg, dict) else None
                if value is None:
                    value = arg.get("description") if isinstance(arg, dict) else ""
                parts.append(str(value or ""))
            text = " ".join(p for p in parts if p).strip()
            # Network failures are reported with their URL via Network.responseReceived.
            if text and not text.startswith("Failed to load resource"):
                console_errors.append(text[:240])
        elif method == "Log.entryAdded":
            entry = params.get("entry") or {}
            if entry.get("level") == "error":
                url = str(entry.get("url") or "")
                text = str(entry.get("text") or "").strip()
                if text and not _is_favicon(url):
                    console_errors.append(text[:240])
        elif method == "Network.responseReceived":
            response = params.get("response") or {}
            try:
                status = int(response.get("status") or 0)
            except (TypeError, ValueError):
                status = 0
            url = str(response.get("url") or "")
            if str(params.get("type") or "") == "Document":
                document_status = status
            if status >= 400 and not _is_favicon(url):
                failed_requests.append({"status": status, "url": url[:200]})
    return (
        list(dict.fromkeys(script_errors))[:8],
        list(dict.fromkeys(console_errors))[:8],
        failed_requests[:8],
        document_status,
    )


async def _probe_once(
    browser: str,
    url: str,
    *,
    width: int,
    height: int,
    wait_ms: int,
    timeout: float,
) -> dict[str, Any]:
    profile = tempfile.mkdtemp(prefix="haoyuan-cdp-")
    proc: subprocess.Popen | None = None
    cdp: _CDP | None = None
    try:
        port = _free_port()
        command = [
            browser,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--hide-scrollbars",
            "--allow-file-access-from-files",
            "--disable-background-networking",
            "--disable-extensions",
            "--mute-audio",
            f"--user-data-dir={profile}",
            f"--window-size={width},{height}",
            f"--remote-debugging-port={port}",
            "about:blank",
        ]
        popen_kwargs: dict[str, Any] = {
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "stdin": subprocess.DEVNULL,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(command, **popen_kwargs)
        base = f"http://127.0.0.1:{port}"
        async with httpx.AsyncClient(timeout=5.0) as client:
            deadline = time.monotonic() + 15
            ready = False
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(f"browser exited early (code {proc.returncode})")
                try:
                    resp = await client.get(f"{base}/json/version")
                    if resp.status_code == 200:
                        ready = True
                        break
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.15)
            if not ready:
                raise RuntimeError("browser DevTools endpoint did not start")
            target = None
            new_url = f"{base}/json/new?{quote(url, safe='')}"
            try:
                resp = await client.put(new_url)
                if resp.status_code in (200, 201):
                    target = resp.json()
            except httpx.HTTPError:
                target = None
            if not target:
                resp = await client.get(new_url)
                if resp.status_code in (200, 201):
                    target = resp.json()
            if not target:
                pages = (await client.get(f"{base}/json/list")).json()
                target = next((t for t in pages if t.get("type") == "page"), None)
                if target is None:
                    raise RuntimeError("no page target available")
        ws_url = target.get("webSocketDebuggerUrl") or ""
        if not ws_url:
            raise RuntimeError("page target has no debugger websocket")
        async with ws_connect(ws_url, max_size=None, open_timeout=15, close_timeout=3) as ws:
            cdp = _CDP(ws)
            await cdp.call("Page.enable")
            await cdp.call("Runtime.enable")
            await cdp.call("Log.enable")
            await cdp.call("Network.enable")
            navigation = await cdp.call("Page.navigate", {"url": url}, timeout=20)
            if navigation.get("errorText"):
                raise RuntimeError(f"navigation failed: {navigation['errorText']}")
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                try:
                    state = await cdp.evaluate("document.readyState", timeout=5)
                except Exception:
                    state = ""
                if state in ("interactive", "complete"):
                    break
                await asyncio.sleep(0.15)
            await asyncio.sleep(max(0, wait_ms) / 1000.0)
            data = await cdp.evaluate(_DIAGNOSTIC_JS, await_promise=True, timeout=35)
            script_errors, console_errors, failed_requests, document_status = _collect_errors(cdp)
            if not isinstance(data, dict):
                data = {"ok": False, "error": "diagnostic script returned no data"}
            data["url"] = url
            data["script_errors"] = script_errors
            data["console_errors"] = console_errors
            data["failed_requests"] = failed_requests
            data["document_status"] = document_status
            return data
    finally:
        if cdp is not None:
            await cdp.close()
        _kill_tree(proc)
        shutil.rmtree(profile, ignore_errors=True)


async def inspect(
    browser: str,
    url: str,
    *,
    width: int = 1440,
    height: int = 900,
    wait_ms: int = 1800,
    timeout: float = 45.0,
) -> dict[str, Any]:
    """Return render diagnostics for ``url``; never raises (returns {"error": ...})."""
    try:
        return await asyncio.wait_for(
            _probe_once(browser, url, width=width, height=height, wait_ms=wait_ms, timeout=timeout),
            timeout=timeout,
        )
    except Exception as exc:  # noqa: BLE001 - diagnostics must never break the tool
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300], "url": url}


def summarize_issues(probe: dict[str, Any]) -> list[str]:
    """Turn a probe result into actionable, model-readable issues."""
    issues: list[str] = []
    if not probe:
        return issues
    if probe.get("error"):
        return [f"render probe unavailable ({probe['error']}); verify the page with web_audit or a browser"]
    hidden = int(probe.get("hidden_text_blocks") or 0)
    if hidden:
        samples = probe.get("hidden_samples") or []
        listed = ", ".join(str(item.get("selector") or "?") for item in samples[:4])
        issues.append(
            f"{hidden} text block(s) are still invisible after load+scroll ({listed}). "
            "Likely opacity:0 / visibility:hidden reveal gating that never fired, or a hidden section: "
            "keep content visible by default and never gate visibility on scroll/JS."
        )
    for label, key in (("runtime script error", "script_errors"), ("console error", "console_errors")):
        errors = probe.get(key) or []
        if errors:
            issues.append(f"{len(errors)} {label}(s): {str(errors[0])[:180]}")
    failed = probe.get("failed_requests") or []
    if failed:
        sample = failed[0]
        issues.append(
            f"{len(failed)} failed request(s): HTTP {sample.get('status')} {str(sample.get('url'))[:140]}"
        )
    visible = int(probe.get("visible_chars") or 0)
    root_chars = int(probe.get("root_chars") or 0)
    if visible < 80 and root_chars < 80:
        issues.append(
            f"page looks nearly empty (visible_chars={visible}, root_chars={root_chars}); "
            "the app likely did not mount or rendered nothing"
        )
    return issues
