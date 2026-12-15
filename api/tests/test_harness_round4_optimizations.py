"""Self-tests for the blank-site prevention pass (round 4).

Covers:
  * web_audit detects attribute-based reveal gating ([data-reveal]) as well as
    class-based (.reveal), including nextTick/mount querySelectorAll patterns;
  * the delivery web audit triggers for web projects actually written this run,
    even when the prompt has no landing-page keyword and output_targets is empty;
  * the runtime render audit resolves served/deploy-info/dist URLs, flags hidden
    content, and (through a fake probe) nudges then blocks a blank deliverable
    instead of marking it done.
"""
from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from core import runtime as runtime_mod
from core.contracts import ToolContext
from tools import dev as dev_tools

_HAS_BROWSER = dev_tools._find_browser() is not None


def _write_project(root, *, css: str, app_vue: str, component: str) -> None:
    (root / "src" / "components").mkdir(parents=True, exist_ok=True)
    (root / "src" / "styles").mkdir(parents=True, exist_ok=True)
    (root / "package.json").write_text('{"scripts":{"build":"vite build"}}', encoding="utf-8")
    (root / "index.html").write_text(
        '<!doctype html><html><head><meta name="viewport" content="width=device-width">'
        '<link rel="stylesheet" href="./src/styles/main.css"></head>'
        '<body><div id="app"></div><script type="module" src="./src/main.js"></script></body></html>',
        encoding="utf-8",
    )
    (root / "src" / "styles" / "main.css").write_text(css, encoding="utf-8")
    (root / "src" / "App.vue").write_text(app_vue, encoding="utf-8")
    (root / "src" / "components" / "Hero.vue").write_text(component, encoding="utf-8")
    (root / "src" / "router.js").write_text(
        "import { createRouter, createWebHashHistory } from 'vue-router'\n"
        "export default createRouter({ history: createWebHashHistory(), routes: [] })\n",
        encoding="utf-8",
    )


REVEAL_ATTR_CSS = (
    "[data-reveal] { opacity: 0; transform: translateY(16px); }\n"
    "[data-reveal].is-visible { opacity: 1; transform: translateY(0); }\n"
)
REVEAL_ATTR_APP = (
    "<template><router-view /></template>\n<script setup>\n"
    "import { onMounted, nextTick } from 'vue'\n"
    "onMounted(() => nextTick(() => {\n"
    "  const nodes = document.querySelectorAll('[data-reveal]')\n"
    "  const o = new IntersectionObserver((es) => es.forEach(e => e.target.classList.add('is-visible')))\n"
    "  nodes.forEach((el) => o.observe(el))\n"
    "}))\n</script>\n"
)
REVEAL_ATTR_HERO = '<template><section><p data-reveal>' + ("hero copy " * 20) + "</p></section></template>\n"


# --------------------------------------------------------------------------- static audit
def test_web_audit_flags_attribute_reveal_with_nexttick(tmp_path):
    site = tmp_path / "site"
    _write_project(site, css=REVEAL_ATTR_CSS, app_vue=REVEAL_ATTR_APP, component=REVEAL_ATTR_HERO)
    ctx = ToolContext(runtime=None, session={"id": "t"}, workspace=str(tmp_path))
    report = dev_tools.web_audit(ctx, {"path": str(site)})
    assert "hidden-by-default attribute '[data-reveal]'" in report
    assert "App.vue" in report
    assert "Hero.vue" in report
    assert "router" in report.lower()


def test_web_audit_accepts_attribute_reveal_with_no_js_fallback(tmp_path):
    site = tmp_path / "site_ok"
    css = REVEAL_ATTR_CSS + "@media (scripting: none) { [data-reveal] { opacity: 1; } }\n"
    _write_project(site, css=css, app_vue=REVEAL_ATTR_APP, component=REVEAL_ATTR_HERO)
    ctx = ToolContext(runtime=None, session={"id": "t"}, workspace=str(tmp_path))
    report = dev_tools.web_audit(ctx, {"path": str(site)})
    assert "hidden-by-default" not in report


def test_web_audit_accepts_attribute_reveal_without_document_query(tmp_path):
    site = tmp_path / "site_ref"
    app = (
        "<template><div data-reveal ref=\"box\">x</div></template>\n<script setup>\n"
        "import { ref, onMounted } from 'vue'\nconst box = ref(null)\n"
        "onMounted(() => { const o = new IntersectionObserver((es) => es.forEach(e => e.target.classList.add('is-visible')));"
        " if (box.value) o.observe(box.value) })\n</script>\n"
    )
    _write_project(site, css=REVEAL_ATTR_CSS, app_vue=app, component='<template><p data-reveal>x</p></template>\n')
    ctx = ToolContext(runtime=None, session={"id": "t"}, workspace=str(tmp_path))
    report = dev_tools.web_audit(ctx, {"path": str(site)})
    assert "hidden-by-default" not in report


# --------------------------------------------------------------------------- delivery gate
def test_looks_like_web_landing_matches_site_words():
    assert runtime_mod._looks_like_web_landing("开发豪源的独立站点讨论区") is True
    assert runtime_mod._looks_like_web_landing("做一个开发者论坛") is True
    assert runtime_mod._looks_like_web_landing("写一个排序脚本") is False


def test_web_audit_advisory_runs_for_written_project_without_output_targets(client, tmp_path):
    from core.harness import harness_instance

    site = tmp_path / "site"
    _write_project(site, css=REVEAL_ATTR_CSS, app_vue=REVEAL_ATTR_APP, component=REVEAL_ATTR_HERO)
    state = {
        "output_targets": [],
        "written_paths": [str(site / "src" / "App.vue"), str(site / "src" / "components" / "Hero.vue")],
        "user_text": "开发一个独立站点",
        "reference_paths": [],
        "web_audit_nudged": False,
    }
    session = {"id": "s_gate", "workspace": str(tmp_path)}
    issues = harness_instance().runtime._web_audit_advisory(session, state)
    assert issues, "delivery audit must run for a written web project even without output_targets"
    joined = " | ".join(issues)
    assert "hidden-by-default attribute '[data-reveal]'" in joined


# --------------------------------------------------------------------------- render audit
def test_render_audit_urls_prefers_http_and_reads_deploy_info(tmp_path):
    project = tmp_path / "proj"
    (project / "dist").mkdir(parents=True)
    (project / "package.json").write_text("{}", encoding="utf-8")
    (project / "dist" / "index.html").write_text("<html></html>", encoding="utf-8")
    only_file = runtime_mod._render_audit_urls({"shell_calls": []}, [str(project)], str(tmp_path))
    assert len(only_file) == 1 and only_file[0].lower().startswith("file:")
    assert only_file[0].lower().endswith("dist/index.html")
    (project / "deploy-info.json").write_text(
        json.dumps({"host": "127.0.0.1", "port": 43210, "url": "http://127.0.0.1:43210/"}),
        encoding="utf-8",
    )
    urls = runtime_mod._render_audit_urls({"shell_calls": []}, [str(project)], str(tmp_path))
    assert urls[0] == "http://127.0.0.1:43210/"
    assert any(item.lower().startswith("file:") for item in urls)


@pytest.mark.skipif(not _HAS_BROWSER, reason="Chrome/Edge is not installed")
def test_render_audit_advisory_flags_hidden_and_accepts_visible_page(client, tmp_path):
    from core.harness import harness_instance

    served = tmp_path / "served"
    served.mkdir()
    (served / "blank.html").write_text(
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        "[data-reveal]{opacity:0}</style></head><body>"
        "<p data-reveal>" + ("hidden copy block " * 12) + "</p></body></html>",
        encoding="utf-8",
    )
    (served / "ok.html").write_text(
        "<!doctype html><html><head><meta charset='utf-8'></head><body>"
        "<p>" + ("visible copy block " * 12) + "</p></body></html>",
        encoding="utf-8",
    )

    class _Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(served), **kwargs)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    try:
        project = tmp_path / "proj"
        (project / "dist").mkdir(parents=True)
        (project / "package.json").write_text("{}", encoding="utf-8")
        (project / "deploy-info.json").write_text(
            json.dumps({"host": "127.0.0.1", "port": port, "url": f"http://127.0.0.1:{port}/blank.html"}),
            encoding="utf-8",
        )
        runtime = harness_instance().runtime
        session = {"id": "s_render", "workspace": str(tmp_path)}
        state = {"shell_calls": []}
        blank_issues = asyncio.run(runtime._render_audit_advisory(session, state, [str(project)]))
        assert blank_issues and any("invisible" in item.lower() or "hidden" in item.lower() for item in blank_issues)
        (project / "deploy-info.json").write_text(
            json.dumps({"host": "127.0.0.1", "port": port, "url": f"http://127.0.0.1:{port}/ok.html"}),
            encoding="utf-8",
        )
        ok_issues = asyncio.run(runtime._render_audit_advisory(session, state, [str(project)]))
        assert ok_issues == []
    finally:
        server.shutdown()
        server.server_close()


# --------------------------------------------------------------------------- end-to-end guard
def _assistant(calls=None, content=""):
    return {
        "type": "message",
        "message": {"role": "assistant", "content": content, "tool_calls": list(calls or [])},
        "usage": {},
        "provider": "mock",
        "model": "mock",
        "fallbacks": [],
        "finish_reason": "tool_calls" if calls else "stop",
    }


def _call(call_id, name, args):
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


def test_blank_web_project_is_nudged_then_blocked(client, tmp_path, monkeypatch):
    from core.harness import harness_instance

    workspace = tmp_path / "ws"
    workspace.mkdir()
    calls = {"n": 0}

    async def fake_stream(provider, model, messages, tools=None, thinking="", strict=None):
        calls["n"] += 1
        if calls["n"] == 1:
            yield _assistant([_call("w1", "write_file", {"path": "site/package.json", "content": '{"name":"s"}'})])
        elif calls["n"] == 2:
            yield _assistant([_call("w2", "write_file", {"path": "site/src/App.vue", "content": "<template><router-view/></template>"})])
        else:
            yield _assistant([], content="完成")

    runtime = harness_instance().runtime
    probes = {"n": 0}

    async def fake_render_audit(session, state, targets):
        probes["n"] += 1
        return ["runtime render check failed: 25 text block(s) are still invisible after load+scroll"]

    monkeypatch.setattr(harness_instance().gateway, "stream", fake_stream)
    monkeypatch.setattr(runtime, "_render_audit_advisory", fake_render_audit)

    session = client.post(
        "/api/sessions",
        json={"kind": "dev", "title": "blank site guard", "workspace": str(workspace),
              "provider": "mock", "model": "mock-deterministic", "gate_mode": "allow_all"},
    ).json()["data"]
    client.post(f"/api/sessions/{session['id']}/messages", json={"content": "开发一个独立站点"})
    deadline = time.time() + 30
    final = None
    while time.time() < deadline:
        final = client.get(f"/api/sessions/{session['id']}").json()["data"]["session"]
        if final["status"] in ("done", "error"):
            break
        time.sleep(0.05)
    events = client.get(f"/api/sessions/{session['id']}/events?limit=5000").json()["data"]
    nudges = [e for e in events if e["type"] == "delivery.audit" and (e.get("payload") or {}).get("nudge") == "render_audit"]
    assert final["status"] == "error"
    assert "deliverable incomplete" in (final.get("error") or "")
    assert "invisible" in (final.get("error") or "")
    assert len(nudges) == 2, [n["payload"] for n in nudges]
    assert probes["n"] >= 3


@pytest.mark.skipif(not _HAS_BROWSER, reason="Chrome/Edge is not installed")
def test_render_audit_falls_back_to_built_file_when_served_url_is_dead(client, tmp_path):
    import socket

    from core.harness import harness_instance

    def _unused_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    dead_http, dead_http2 = _unused_port(), _unused_port()
    project = tmp_path / "proj"
    (project / "dist").mkdir(parents=True)
    (project / "package.json").write_text("{}", encoding="utf-8")
    (project / "dist" / "index.html").write_text(
        "<!doctype html><html><body><p>" + ("visible content " * 30) + "</p></body></html>",
        encoding="utf-8",
    )
    (project / "deploy-info.json").write_text(
        json.dumps({"host": "127.0.0.1", "port": dead_http, "url": f"http://127.0.0.1:{dead_http}/"}),
        encoding="utf-8",
    )
    state = {"shell_calls": [f"echo python -m http.server {dead_http2}"]}
    runtime = harness_instance().runtime
    issues = asyncio.run(
        runtime._render_audit_advisory({"id": "s_fallback", "workspace": str(tmp_path)}, state, [str(project)])
    )
    assert issues == []
