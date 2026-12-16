---
name: web-delivery-kit
title: Web Delivery Kit
description: Landing/static sites that ship production server behavior, balanced hero typography, gallery interactions and an automated self-test.
kinds: dev
triggers: 官网,落地页,静态站,站点,展示页,lightbox,gallery,gzip,CSP,robots,sitemap,响应式,白底
version: 1.1.0
---

## Install the kit first (mandatory)
Call `web_delivery_kit` with `action=info` to list templates, then `action=install` (target `.`) to copy them into the workspace **before** building the site. Keep the project's own framework and layout when a reference or existing site is present; only adopt kit pieces that are missing. Do NOT hand-write a bare `http.createServer` / `http.server` static server when the kit's `static-server.mjs` is available.

## Mandatory production server checklist
- Copy/adapt `static-server.mjs`: gzip (and brotli when accepted) for HTML/JS/CSS/JSON/SVG/XML, cached by mtime; support `--root dist` or argv root.
- `/assets/*`: `Cache-Control: public, max-age=31536000, immutable`; HTML: `no-cache, must-revalidate`. When serving at the loopback root `http://127.0.0.1:<port>/`, build with Vite's default `base: '/'` so `dist/index.html` references `/assets/...` absolutely; only use `./` for sub-path deployments.
- Security headers: CSP, `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy`.
- SPA deep-link fallback returns HTML 200; missing asset paths return 404.
- Ship `robots.txt` and `sitemap.xml` in the public/dist output.
- Verify the live deploy URL actually returns `Content-Encoding: gzip` (or br) and immutable cache headers for `/assets/*`; a 200 without compression/cache headers is not production-ready.

## Typography and interaction gates
- Hero H1: `text-wrap: balance`, width ≥ 880px or font-size ≤ 3.8rem at 1440px; no single-character orphan line at 1440/1024/1920.
- Gallery: tab switching, Lightbox, Escape/ArrowLeft/ArrowRight keyboard support, lazy images with alt text.
- FAQ accordion with `aria-expanded`; copy buttons with visible success feedback.
- Grids use `minmax(0, 1fr)` and children `min-width: 0`; check `overflowX == 0` at 1440/1024/768/390.
- Honour an explicit theme from the user (e.g. 白色背景 means body background `#ffffff`).

## Deliverables and verification
- Ship `README.md` (project overview, layout, scripts, deploy/start command) and keep all source modular (no single file > 1200 lines).
- Install copies `static-server.mjs`, `self-test.mjs` and `tests/selftest.py` to the target: serve with `node static-server.mjs <dist> <port>`, then run BOTH `node self-test.mjs <url>` and `python tests/selftest.py <url>`. Also run `web_audit` and `web_screenshot` at 1440x900 and 430x900. Require zero console errors, zero failed requests, zero 4xx/404, no orphan H1 lines, and gzip/immutable-cache/security headers verified with curl/HEAD on the live URL.
- If any `/api/*` backend exists, unknown `/api/*` routes must return HTTP 404 JSON (never SPA HTML fallback). Keep every source file under 1200 lines.
- Write `deploy-info.json` (url/host/port/pid/health_url/status/start_command) in the project root and keep the server running.
