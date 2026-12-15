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
  const selectorOf = (el) => {
    let selector = el.tagName.toLowerCase();
    if (el.id) selector += '#' + el.id;
    const cls = typeof el.className === 'string'
      ? el.className.trim().split(/\s+/).filter(Boolean).slice(0, 3)
      : [];
    if (cls.length) selector += '.' + cls.join('.');
    return selector;
  };
  const clientWidth = document.documentElement.clientWidth || window.innerWidth || 0;
  const scrollWidth = Math.max(
    document.documentElement.scrollWidth || 0,
    document.body ? document.body.scrollWidth || 0 : 0
  );
  const overflowX = Math.max(0, scrollWidth - clientWidth);
  const overflowOffenders = [];
  if (overflowX > 1) {
    for (const el of Array.from(document.querySelectorAll('body *'))) {
      if (SKIP.has(el.tagName)) continue;
      const r = el.getBoundingClientRect();
      if (r.width <= 1 || r.height <= 1) continue;
      const st = getComputedStyle(el);
      if (st.display === 'none' || st.visibility === 'hidden' || st.visibility === 'collapse') continue;
      const over = Math.max(Math.round(r.right - clientWidth), Math.round(-r.left));
      if (over <= 1) continue;
      overflowOffenders.push({
        selector: selectorOf(el),
        tag: el.tagName.toLowerCase(),
        width: Math.round(r.width),
        right: Math.round(r.right),
        overflow: over,
        text: norm(el.textContent || '').slice(0, 60),
      });
      if (overflowOffenders.length >= 240) break;
    }
    overflowOffenders.sort((a, b) => b.overflow - a.overflow);
    overflowOffenders.length = Math.min(overflowOffenders.length, 8);
  }
  const allButtons = Array.from(document.querySelectorAll('button, [role="button"]'));
  const buttonsWithoutName = allButtons.filter((el) => {
    const label = (el.getAttribute('aria-label') || el.getAttribute('title') || el.innerText || '').trim();
    return !label && !el.querySelector('svg title, img[alt]');
  });
  const images = Array.from(document.querySelectorAll('img'));
  const imagesMissingAlt = images.filter((img) => !(img.getAttribute('alt') || '').trim());
  const a11y = {
    h1_count: document.querySelectorAll('h1').length,
    heading_count: document.querySelectorAll('h1,h2,h3,h4,h5,h6').length,
    buttons_total: allButtons.length,
    buttons_without_name: buttonsWithoutName.length,
    images_total: images.length,
    images_missing_alt: imagesMissingAlt.length,
    lang: document.documentElement.lang || '',
    title_present: !!document.title.trim(),
  };
  const layoutWarnings = [];
  const viewportWidth = window.innerWidth || clientWidth || 0;
  if (viewportWidth >= 1024) {
    for (const el of Array.from(document.querySelectorAll('aside, [class*="sidebar" i], [class*="side-nav" i], [class*="side-panel" i]'))) {
      if (SKIP.has(el.tagName)) continue;
      const r = el.getBoundingClientRect();
      const st = getComputedStyle(el);
      if (st.display === 'none' || st.visibility === 'hidden' || r.width <= 1 || r.height <= 1) continue;
      if (r.width > viewportWidth * 0.72 && r.height < window.innerHeight * 0.9) {
        layoutWarnings.push({
          type: 'sidebar_full_width',
          selector: selectorOf(el),
          width: Math.round(r.width),
          height: Math.round(r.height),
          viewport_width: viewportWidth,
          detail: 'sidebar/navigation element spans almost the full desktop viewport width; its layout CSS class is likely not applied to the root element',
        });
        break;
      }
    }
  }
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
    client_width: Math.round(clientWidth),
    scroll_width: Math.round(scrollWidth),
    overflow_x: Math.round(overflowX),
    overflow_offenders: overflowOffenders,
    a11y: a11y,
    layout_warnings: layoutWarnings,
    h1_count: a11y.h1_count,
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
    viewports: list[int] | None = None,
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
            widths: list[int] = []
            for value in viewports or []:
                try:
                    number = int(value)
                except (TypeError, ValueError):
                    continue
                if number >= 240 and number not in widths:
                    widths.append(number)
            if width and width not in widths:
                widths.insert(0, int(width))
            if not widths:
                widths = [int(width)]
            results: list[dict[str, Any]] = []
            for view_width in widths:
                if len(widths) > 1:
                    try:
                        await cdp.call(
                            "Emulation.setDeviceMetricsOverride",
                            {
                                "width": int(view_width),
                                "height": int(height),
                                "deviceScaleFactor": 1,
                                "mobile": False,
                            },
                            timeout=10,
                        )
                        await asyncio.sleep(0.22)
                    except Exception:
                        pass
                item = await cdp.evaluate(_DIAGNOSTIC_JS, await_promise=True, timeout=35)
                if not isinstance(item, dict):
                    item = {"ok": False, "error": "diagnostic script returned no data"}
                item["requested_width"] = int(view_width)
                results.append(item)
            script_errors, console_errors, failed_requests, document_status = _collect_errors(cdp)
            data = dict(results[0]) if results else {"ok": False, "error": "diagnostic script returned no data"}
            per_viewport: list[dict[str, Any]] = []
            max_overflow = 0
            offenders: list[dict[str, Any]] = []
            layout_warnings: list[dict[str, Any]] = []
            for item in results:
                overflow = int(item.get("overflow_x") or 0)
                max_overflow = max(max_overflow, overflow)
                for warning in item.get("layout_warnings") or []:
                    tagged = dict(warning) if isinstance(warning, dict) else {"detail": str(warning)}
                    tagged["viewport_width"] = int(
                        (item.get("viewport") or {}).get("width") or item.get("requested_width") or 0
                    )
                    layout_warnings.append(tagged)
                for offender in item.get("overflow_offenders") or []:
                    tagged = dict(offender) if isinstance(offender, dict) else {"selector": str(offender)}
                    tagged["viewport_width"] = int(
                        (item.get("viewport") or {}).get("width") or item.get("requested_width") or 0
                    )
                    offenders.append(tagged)
                per_viewport.append(
                    {
                        "width": int(
                            (item.get("viewport") or {}).get("width") or item.get("requested_width") or 0
                        ),
                        "requested_width": item.get("requested_width"),
                        "client_width": item.get("client_width"),
                        "scroll_width": item.get("scroll_width"),
                        "overflow_x": overflow,
                        "overflow_offenders": item.get("overflow_offenders") or [],
                        "hidden_text_blocks": int(item.get("hidden_text_blocks") or 0),
                        "visible_chars": int(item.get("visible_chars") or 0),
                    }
                )
            offenders.sort(key=lambda entry: int(entry.get("overflow") or 0), reverse=True)
            data["viewports"] = per_viewport
            data["overflow_x"] = max_overflow
            data["overflow_offenders"] = offenders[:10]
            data["layout_warnings"] = layout_warnings[:8]
            data["layout"] = {
                "overflow_x": max_overflow,
                "offenders": offenders[:10],
                "warnings": layout_warnings[:8],
                "viewports": per_viewport,
            }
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
    viewports: list[int] | None = None,
) -> dict[str, Any]:
    """Return render diagnostics for ``url``; never raises (returns {"error": ...})."""
    try:
        extra = timeout
        if viewports and len(viewports) > 1:
            extra = timeout + 20 * (len(viewports) - 1)
        return await asyncio.wait_for(
            _probe_once(
                browser,
                url,
                width=width,
                height=height,
                wait_ms=wait_ms,
                timeout=timeout,
                viewports=viewports,
            ),
            timeout=extra,
        )
    except Exception as exc:  # noqa: BLE001 - diagnostics must never break the tool
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300], "url": url}


def a11y_issues(probe: dict[str, Any]) -> list[str]:
    """Non-blocking accessibility / semantics advisories."""
    if not probe or probe.get("error"):
        return []
    advisories: list[str] = []
    info = probe.get("a11y") if isinstance(probe.get("a11y"), dict) else {}
    h1_count = int(info.get("h1_count") if info.get("h1_count") is not None else (probe.get("h1_count") or 0))
    if h1_count == 0:
        advisories.append("missing <h1>: add exactly one visible page heading")
    elif h1_count > 1:
        advisories.append(f"multiple <h1> headings ({h1_count}); keep exactly one")
    missing_alt = int(info.get("images_missing_alt") or 0)
    if missing_alt:
        advisories.append(f"{missing_alt} <img> element(s) missing alt text")
    unnamed = int(info.get("buttons_without_name") or 0)
    if unnamed:
        advisories.append(f"{unnamed} button(s) have no accessible name (text, aria-label or title)")
    return advisories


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
    overflow = int(probe.get("overflow_x") or 0)
    if overflow > 1:
        offenders = probe.get("overflow_offenders") or []
        parts: list[str] = []
        for offender in offenders[:5]:
            if not isinstance(offender, dict):
                continue
            width = offender.get("viewport_width")
            label = str(offender.get("selector") or "?")
            amount = offender.get("overflow")
            suffix = f"@ {width}px" if width else ""
            if amount is not None:
                label += f" (+{amount}px)"
            parts.append(f"{label}{(' ' + suffix) if suffix else ''}")
        listed = ", ".join(parts) if parts else "see render_check.overflow_offenders"
        widths = []
        for item in probe.get("viewports") or []:
            try:
                if int(item.get("overflow_x") or 0) > 1:
                    widths.append(str(item.get("width") or item.get("requested_width") or "?"))
            except (TypeError, ValueError):
                continue
        where = f" at viewport(s) {', '.join(widths)}" if widths else ""
        issues.append(
            f"horizontal overflow{where}: page is {overflow}px wider than the viewport ({listed}). "
            "Fix layout-level overflow: use grid-template-columns: repeat(2, minmax(0,1fr)), "
            "set min-width:0 / max-width:100% on grid children and white-space:pre code blocks; "
            "never rely on body overflow-x:hidden."
        )
    warnings = probe.get("layout_warnings") or []
    if warnings:
        first = warnings[0] if isinstance(warnings[0], dict) else {}
        selector = str(first.get("selector") or "sidebar")
        width = first.get("viewport_width") or "desktop"
        detail = str(first.get("detail") or "layout element spans the full desktop viewport width")
        issues.append(
            f"layout anomaly at {width}px: {selector} — {detail}. Check that the CSS layout class "
            "(e.g. .cockpit/.app-shell) is actually applied to the template root element; a class-name "
            "mismatch collapses the sidebar/main/panel layout into stacked full-width rows."
        )
    return issues
