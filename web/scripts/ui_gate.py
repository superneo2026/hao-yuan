"""Playwright leg of web/scripts/ui-gate.mjs (dual viewport, errors, links, overflow)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8030").rstrip("/")
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "ui-gate.json")
SHOTS = Path(sys.argv[3]) if len(sys.argv) > 3 else None

CHECKS: list[dict] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    CHECKS.append({"name": name, "ok": bool(ok), "detail": str(detail)})


def browser_path() -> str | None:
    for candidate in (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ):
        if Path(candidate).is_file():
            return candidate
    return None


def main() -> int:
    with sync_playwright() as playwright:
        kwargs = {"headless": True}
        executable = browser_path()
        if executable:
            kwargs["executable_path"] = executable
        browser = playwright.chromium.launch(**kwargs)
        for width, height in ((1440, 900), (430, 900)):
            page = browser.new_page(viewport={"width": width, "height": height})
            console_errors: list[str] = []
            page_errors: list[str] = []
            failed: list[str] = []
            bad_responses: list[str] = []
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.on("requestfailed", lambda req: failed.append(req.url))
            page.on(
                "response",
                lambda res: bad_responses.append(f"{res.status} {res.url}")
                if res.status >= 400 and "__missing_gate_route__" not in res.url
                else None,
            )
            page.goto(BASE + "/", wait_until="networkidle", timeout=45000)
            page.wait_for_timeout(800)
            metrics = page.evaluate(
                """() => {
                const anchors = Array.from(document.querySelectorAll('a[href]')).map(a => a.getAttribute('href') || '');
                const badLinks = anchors.filter(href => {
                  if (!/^https?:/i.test(href)) return false;
                  if (href.includes('…') || /[\\u4e00-\\u9fff]/.test(href)) return true;
                  try { new URL(href); } catch { return true; }
                  return false;
                });
                return {
                  overflowX: Math.max(0, document.documentElement.scrollWidth - window.innerWidth),
                  badLinks,
                  h1: document.querySelectorAll('h1').length,
                  title: document.title,
                  bg: getComputedStyle(document.body).backgroundColor,
                  textLength: (document.body.innerText || '').trim().length
                };
            }"""
            )
            check(f"{width} overflowX=0", metrics["overflowX"] <= 0, metrics["overflowX"])
            check(f"{width} console errors=0", not console_errors, "; ".join(console_errors)[:500])
            check(f"{width} page errors=0", not page_errors, "; ".join(page_errors)[:500])
            check(f"{width} failed requests=0", not failed, "; ".join(failed)[:500])
            check(f"{width} http errors=0", not bad_responses, "; ".join(bad_responses)[:500])
            check(f"{width} links valid", not metrics["badLinks"], "; ".join(metrics["badLinks"])[:500])
            check(f"{width} page rendered", metrics["textLength"] > 0, metrics["textLength"])
            check(f"{width} title present", bool(metrics["title"]), metrics["title"])
            if SHOTS:
                SHOTS.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(SHOTS / f"ui-gate-{width}.png"), full_page=False)
            page.close()
        browser.close()
    failed = [item for item in CHECKS if not item["ok"]]
    OUT.write_text(json.dumps({"base": BASE, "ok": not failed, "checks": CHECKS}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
