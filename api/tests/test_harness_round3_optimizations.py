"""Self-tests for the blank-site prevention pass (round 3).

web_screenshot now:
  * loads ES modules from file:// and waits for the app to mount before capture;
  * accepts a deployed http(s) URL in addition to a workspace path;
  * returns a text render_check (hidden text blocks after load+scroll, script and
    console errors, visible chars, sections) so a blank page is reported as an issue.

Browser-backed tests are skipped when Chrome/Edge is not installed.
"""
from __future__ import annotations

import asyncio
import json
import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from core.contracts import ToolContext
from tools import browser_probe, dev

_HAS_BROWSER = dev._find_browser() is not None
pytestmark = pytest.mark.skipif(not _HAS_BROWSER, reason="Chrome/Edge is not installed")


def _ctx(workspace):
    return ToolContext(runtime=None, session={"id": "t"}, workspace=str(workspace))


def _shot(tmp_path, args):
    return json.loads(asyncio.run(dev.web_screenshot(_ctx(tmp_path), args)))


def test_web_screenshot_reports_render_ok_for_visible_page(tmp_path):
    page = tmp_path / "ok.html"
    page.write_text(
        "<!doctype html><html><head><meta charset='utf-8'><title>OK</title></head>"
        "<body><h1>Hello</h1><section><p>" + ("visible content " * 30) + "</p></section></body></html>",
        encoding="utf-8",
    )
    result = _shot(tmp_path, {"path": "ok.html"})
    assert result["ok"] is True
    assert result["render_ok"] is True, result["issues"]
    check = result["render_check"]
    assert check["hidden_text_blocks"] == 0
    assert check["hidden_samples"] == []
    assert check["visible_chars"] > 100
    assert check["script_errors"] == []
    assert os.path.isfile(result["path"]) and os.path.getsize(result["path"]) > 0


def test_web_screenshot_flags_hidden_blank_sections(tmp_path):
    page = tmp_path / "blank.html"
    page.write_text(
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        ".reveal { opacity: 0; transform: translateY(20px); }"
        ".reveal.is-visible { opacity: 1; }"
        "</style></head><body><header>头部可见内容</header>"
        "<section id='top'>" + "<p>首屏可见的文字段落，长度足够长以通过检测阈值。</p>" * 4 + "</section>"
        "<section id='middle'><div class='kpis reveal'>"
        + "<p>这一整块内容被 opacity 0 隐藏，页面中间出现空白。</p>" * 4
        + "</div></section></body></html>",
        encoding="utf-8",
    )
    result = _shot(tmp_path, {"path": "blank.html"})
    assert result["ok"] is True
    assert result["render_ok"] is False
    check = result["render_check"]
    assert check["hidden_text_blocks"] >= 1
    assert any("reveal" in str(item.get("selector") or "") for item in check["hidden_samples"])
    assert any("invisible" in issue.lower() or "hidden" in issue.lower() for issue in result["issues"])


def test_render_probe_scrolls_and_sees_scroll_revealed_content(tmp_path):
    page = tmp_path / "scroll.html"
    page.write_text(
        "<!doctype html><html><head><meta charset='utf-8'><style>"
        "body{margin:0}.spacer{height:1800px}.gate{opacity:0;transition:opacity .1s}.gate.on{opacity:1}"
        "</style></head><body><div class='spacer'></div>"
        "<div id='late' class='gate'>" + "<p>滚动之后才显示的内容块，长度足够被检测到。</p>" * 4 + "</div>"
        "<script>const el=document.getElementById('late');"
        "new IntersectionObserver((es)=>es.forEach(e=>{if(e.isIntersecting)e.target.classList.add('on')}),{threshold:0.1}).observe(el);"
        "</script></body></html>",
        encoding="utf-8",
    )
    result = _shot(tmp_path, {"path": "scroll.html"})
    check = result["render_check"]
    assert check["hidden_text_blocks"] == 0, check["hidden_samples"]
    assert result["render_ok"] is True, result["issues"]


def test_render_probe_captures_script_errors(tmp_path):
    page = tmp_path / "broken.html"
    page.write_text(
        "<!doctype html><html><head><meta charset='utf-8'></head><body><h1>Broken</h1>"
        "<p>" + ("static text " * 20) + "</p>"
        "<script>throw new Error('boom-marker-42')</script></body></html>",
        encoding="utf-8",
    )
    result = _shot(tmp_path, {"path": "broken.html"})
    check = result["render_check"]
    assert any("boom-marker-42" in err for err in (check.get("script_errors") or [])), check
    assert result["render_ok"] is False
    assert any("error" in issue.lower() for issue in result["issues"])


def test_web_screenshot_accepts_deployed_url(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text(
        "<!doctype html><html><head><meta charset='utf-8'><title>served</title></head>"
        "<body><h1>Served page</h1><p>" + ("served visible content " * 20) + "</p></body></html>",
        encoding="utf-8",
    )

    class _Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(site), **kwargs)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        result = _shot(tmp_path, {"url": url})
    finally:
        server.shutdown()
        server.server_close()
    assert result["url"] == url
    assert result["render_ok"] is True, result["issues"]
    assert result["render_check"]["visible_chars"] > 100
    assert os.path.isfile(result["path"])


def test_web_screenshot_accepts_directory_with_index(tmp_path):
    site = tmp_path / "dist"
    site.mkdir()
    (site / "index.html").write_text(
        "<!doctype html><html><head><meta charset='utf-8'></head><body><h1>Dir</h1>"
        "<p>" + ("directory index content " * 20) + "</p></body></html>",
        encoding="utf-8",
    )
    result = _shot(tmp_path, {"path": "dist"})
    assert result["render_ok"] is True, result["issues"]
    assert result["url"].lower().endswith("dist/index.html")


def test_web_screenshot_rejects_missing_target_and_bad_url(tmp_path):
    with pytest.raises(ValueError):
        asyncio.run(dev.web_screenshot(_ctx(tmp_path), {}))
    with pytest.raises(ValueError):
        asyncio.run(dev.web_screenshot(_ctx(tmp_path), {"url": "ftp://example.com/x"}))


def test_orchestration_summary_exists_before_status_done(client, tmp_path, monkeypatch):
    """merge_all must publish the origin summary before status flips to done."""
    import main
    from core.storage import new_id as storage_new_id
    from harness import orchestrator as orch_mod

    harness = main.harness
    storage = harness.storage
    ws = tmp_path / "orch-ws"
    ws.mkdir()

    async def setup():
        origin = await storage.create_session(kind="general", title="origin race", provider="mock", model="mock")
        orch = await storage.create_orchestration("Goal", str(ws), "", origin["id"])
        await storage.add_orch_task({
            "id": storage_new_id("t"),
            "orch_id": orch["id"],
            "seq": 1,
            "role": "backend",
            "title": "Task",
            "instruction": "do",
            "status": "done",
            "session_id": "",
        })
        await storage.update_orchestration(orch["id"], status="merging")
        return origin["id"], orch["id"]

    origin_id, oid = asyncio.run(setup())
    observed: dict = {}
    original_update = storage.update_orchestration

    async def spy(target, **fields):
        await original_update(target, **fields)
        if fields.get("status") == "done":
            rows = await storage.list_messages(origin_id)
            observed["summary_before_done"] = any(
                row.get("tool_name") == f"orch-summary:{oid}" for row in rows
            )

    monkeypatch.setattr(storage, "update_orchestration", spy)
    ok = asyncio.run(orch_mod.merge_all(harness, oid))
    assert ok is True
    assert observed.get("summary_before_done") is True
