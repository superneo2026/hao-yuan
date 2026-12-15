from __future__ import annotations

import asyncio
import json

import pytest

from core.contracts import ToolContext
from tools import browser_probe, dev


def test_summarize_issues_reports_horizontal_overflow_and_offenders():
    probe = {
        "visible_chars": 500,
        "root_chars": 500,
        "overflow_x": 2243,
        "overflow_offenders": [
            {"selector": "section.quick-card", "overflow": 2243, "width": 2056, "viewport_width": 1440}
        ],
        "viewports": [
            {"width": 1440, "overflow_x": 2243},
            {"width": 390, "overflow_x": 1684},
        ],
    }
    issues = browser_probe.summarize_issues(probe)
    joined = " | ".join(issues)
    assert "horizontal overflow" in joined
    assert "section.quick-card" in joined
    assert "minmax(0,1fr)" in joined


def test_web_audit_flags_bare_grid_with_pre_and_no_min_width(tmp_path):
    (tmp_path / "index.html").write_text(
        "<!doctype html><html><head><meta name='viewport' content='width=device-width'>"
        "<link rel='stylesheet' href='main.css'><title>t</title></head>"
        "<body><header>h</header><h1>t</h1><main><section><p>x</p></section></main></body></html>",
        encoding="utf-8",
    )
    (tmp_path / "main.css").write_text(
        ".quick-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }\n"
        ".code-block { white-space: pre; overflow-x: auto; }\n"
        "body { overflow-x: hidden; }\n",
        encoding="utf-8",
    )
    report = dev.web_audit(ToolContext(runtime=None, session={"id": "t"}, workspace=str(tmp_path)), {"path": "."})
    assert "layout overflow risk" in report
    assert "minmax(0,1fr)" in report or "minmax(0, 1fr)" in report


def test_web_audit_accepts_fixed_grid_minmax(tmp_path):
    (tmp_path / "index.html").write_text(
        "<!doctype html><html><head><meta name='viewport' content='width=device-width'>"
        "<link rel='stylesheet' href='main.css'><title>t</title></head>"
        "<body><header>h</header><h1>t</h1><main><section><p>x</p></section></main></body></html>",
        encoding="utf-8",
    )
    (tmp_path / "main.css").write_text(
        ".quick-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); }\n"
        ".quick-card, .code-block { min-width: 0; max-width: 100%; }\n"
        ".code-block { white-space: pre; overflow-x: auto; }\n",
        encoding="utf-8",
    )
    report = dev.web_audit(ToolContext(runtime=None, session={"id": "t"}, workspace=str(tmp_path)), {"path": "."})
    assert "layout overflow risk" not in report


_HAS_BROWSER = dev._find_browser() is not None


@pytest.mark.skipif(not _HAS_BROWSER, reason="Chrome/Edge is not installed")
def test_web_screenshot_detects_responsive_overflow(tmp_path):
    page = tmp_path / "overflow.html"
    page.write_text(
        "<!doctype html><html><head><meta charset='utf-8'><title>Overflow</title><style>"
        "body{margin:0}.quick-grid{display:grid;grid-template-columns:1fr 1fr;gap:20px}"
        ".quick-card{width:2056px}.code-block{white-space:pre;overflow-x:auto}"
        "</style></head><body><h1>Quick start</h1><section class='quick-grid'>"
        "<div class='quick-card'><pre class='code-block'>"
        + ("python -m venv .venv && pip install something-long " * 4)
        + "</pre></div><div class='quick-card'><p>" + ("content " * 40) + "</p></div></section></body></html>",
        encoding="utf-8",
    )
    ctx = ToolContext(runtime=None, session={"id": "t"}, workspace=str(tmp_path))
    result = json.loads(
        asyncio.run(dev.web_screenshot(ctx, {"path": "overflow.html", "wait_ms": 800}))
    )
    assert result["render_ok"] is False
    assert result["overflow_x"] > 0
    assert any("overflow" in str(item).lower() for item in result["issues"])
    assert result["viewports"]
    selectors = " ".join(str(item.get("selector") or "") for item in result["overflow_offenders"])
    assert "quick-card" in selectors or "quick-grid" in selectors
