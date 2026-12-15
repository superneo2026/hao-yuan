---
name: web-delivery-kit
title: Web Delivery Kit
description: Landing/static sites that ship production server behavior, balanced hero typography, gallery interactions and an automated self-test.
kinds: dev
triggers: 官网,官网,落地页,静态站,站点,展示页,lightbox,gallery,gzip,CSP,robots,sitemap,响应式,白底
version: 1.0.0
---

## Use the kit instead of rebuilding boilerplate
Call `web_delivery_kit` with `action=info` to list templates, or `action=install` to copy them into the workspace before editing. Keep the project's own framework and layout when a reference or existing site is present; only adopt kit pieces that are missing.

## Mandatory production server checklist
- gzip (and brotli when accepted) for HTML/JS/CSS/JSON/SVG/XML, cached by mtime.
- `/assets/*`: `Cache-Control: public, max-age=31536000, immutable`; HTML: `no-cache, must-revalidate`.
- Security headers: CSP, `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy`.
- SPA deep-link fallback returns HTML 200; missing asset paths return 404.
- Ship `robots.txt` and `sitemap.xml` in the public/dist output.

## Typography and interaction gates
- Hero H1: `text-wrap: balance`, width ≥ 880px or font-size ≤ 3.8rem at 1440px; no single-character orphan line at 1440/1024/1920.
- Gallery: tab switching, Lightbox, Escape/ArrowLeft/ArrowRight keyboard support, lazy images with alt text.
- FAQ accordion with `aria-expanded`; copy buttons with visible success feedback.
- Grids use `minmax(0, 1fr)` and children `min-width: 0`; check `overflowX == 0` at 1440/1024/768/390.

## Verification
Run `npm run test:self` (or `node templates/self-test.mjs <url>`), `web_audit`, and `web_screenshot` at 1440x900 and 430x900. Require zero console errors, zero failed requests, zero 4xx/404, no orphan H1 lines, and gzip/security headers verified with curl/HEAD.
