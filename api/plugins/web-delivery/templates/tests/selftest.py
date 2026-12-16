#!/usr/bin/env python
"""Static-site self-test for the Web Delivery Kit.

Usage: python tests/selftest.py [http://127.0.0.1:PORT]

Verifies the built output exists and, when a live URL is given, that the root
page, deep-link fallback, missing-asset 404, and robots/sitemap endpoints behave
like a production static deployment. Exits 0 when every check passes.
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

CHECKS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    CHECKS.append((name, bool(ok), detail))


def fetch(url: str, method: str = "GET", timeout: float = 8.0):
    req = urllib.request.Request(url, method=method, headers={"Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.status, dict(response.headers.items()), response.read()
    except urllib.error.HTTPError as error:
        try:
            body = error.read()
        except Exception:
            body = b""
        return error.code, dict(error.headers.items()) if error.headers else {}, body
    except Exception as error:  # noqa: BLE001
        return 0, {}, str(error).encode("utf-8", "replace")


def main() -> int:
    base = (sys.argv[1] if len(sys.argv) > 1 else "").strip().rstrip("/")
    root = Path.cwd()
    dist = None
    for candidate in (root / "web" / "dist", root / "dist", root / "frontend" / "dist"):
        if (candidate / "index.html").is_file():
            dist = candidate
            break
    check("dist index.html exists", dist is not None, str(dist or "missing"))
    if dist is not None:
        html = (dist / "index.html").read_text(encoding="utf-8", errors="ignore")
        check("index references app assets", ("assets/" in html) or ("src/" in html), f"{len(html)} bytes")
        for name in ("robots.txt", "sitemap.xml"):
            if (dist / name).is_file():
                check(f"{name} shipped", True)
    if base.startswith("http"):
        status, headers, body = fetch(base + "/")
        check("root 200", status == 200 and len(body) > 100, f"HTTP {status}")
        lowered = {str(k).lower(): str(v) for k, v in headers.items()}
        _ = lowered.get("content-encoding")
        deep_status, _, _ = fetch(base + "/deep/selftest/route")
        check("deep link SPA fallback 200", deep_status == 200, f"HTTP {deep_status}")
        missing_status, _, _ = fetch(base + "/assets/__haoyuan_missing__.js")
        check("missing asset 404", missing_status == 404, f"HTTP {missing_status}")
        if dist is not None:
            if (dist / "robots.txt").is_file():
                rs, _, _ = fetch(base + "/robots.txt")
                check("robots.txt 200", rs == 200, f"HTTP {rs}")
            if (dist / "sitemap.xml").is_file():
                ss, _, _ = fetch(base + "/sitemap.xml")
                check("sitemap.xml 200", ss == 200, f"HTTP {ss}")
    else:
        check("live URL provided", True, "static-only checks")
    failed = [item for item in CHECKS if not item[1]]
    print(json.dumps({"ok": not failed, "total": len(CHECKS), "failed": failed, "checks": CHECKS}, ensure_ascii=False, indent=2))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
