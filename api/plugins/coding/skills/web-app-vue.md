---
name: web-app-vue
title: Vue3 + FastAPI Full-Stack Site Delivery
description: Build a premium, deployable Vue3 (Vite) site with an optional FastAPI backend, correctly hosted under an arbitrary sub-path, and verify it end-to-end before finishing.
kinds: dev
triggers: vue3,vue,vite,前端,前端开发,单页应用,spa,官网,主站,文档站,站点,页面,落地页,fastapi,全栈,部署,响应式,设计系统,构建,build
version: 1.5.0
---

## When this applies
The user asks for a website / landing page / official site / docs site, especially with **Vue3**, **Vite**, **SPA**, **FastAPI**, or a deployment URL that contains a **sub-path** (e.g. `/testing/haoyuan-site/…/{timestamp}/`). If a reference page is explicitly provided, `web-delivery` fidelity rules win over the default theme below.

## User-specified layout wins over the default layout
The "Project layout" below is the default. If the user explicitly names a frontend directory (e.g. `前端目录 web`), put `package.json`, `vite.config.js`, `index.html`, `src/`, `public/` and built `dist/` **inside `<project-root>/web/`** — never directly at the project root. Verify the directory structure after writing.

## Layout/class contract (must match)
Define the desktop shell layout class once in CSS (e.g. `.cockpit` for a 3-column app, `.layout`/`.shell` for a site) and use the **exact same class** on the root element in the template. Before finishing run `web_audit` (it flags CRITICAL CSS/template class mismatches) and `web_screenshot`; inspect `render_check.layout_warnings` and `issues` — a clean render with a full-width sidebar means the layout class was not applied.

## Non-negotiable deployment contract (the #1 failure we fix)
A site is only "done" when it works at the exact public sub-path, not just on `localhost/`.

1. Choose the bundler base from the **actual deployment URL**: if the app is served at the loopback root `http://127.0.0.1:<port>/`, keep Vite's default `base: '/'` so `dist/index.html` references `/assets/...` absolute (this also lets production header checks find the hashed assets). Only use `base: './'` (or `base: '/sub/path/'`) when the user explicitly deploys under a sub-path; verify the built index and one hashed asset over HTTP at the real URL either way.
2. Use a **hash router** (`createWebHashHistory()`) for a static sub-path deploy, or `createWebHistory(import.meta.env.BASE_URL)` only when the server provides SPA fallback. Hash routing is the safe default.
3. Output must be built to `dist/` and be world-readable (`0644` files, `0755` dirs).
4. After build, confirm the asset URLs match the chosen base: at a root deployment `dist/index.html` should contain `/assets/...` and a live `GET /assets/<hashed>.js` must return `Content-Encoding: gzip`/`br` and `Cache-Control: public, max-age=31536000, immutable`; under a sub-path it must not contain bare `/assets/...`. Check it:
   ```bash
   grep -nE '(src|href)="/(assets|favicon)' dist/index.html && echo "absolute base" || echo "relative base"
   ```

## Project layout (Vue3 + Vite)
```
package.json            scripts: dev, build, preview
vite.config.js          base:'./', plugin-vue
index.html              <html lang="zh-CN">, viewport, title, meta description, og tags
src/main.js             createApp(App).use(router).mount('#app')
src/router.js           createWebHashHistory(), routes
src/App.vue             <SiteHeader/> <router-view/> <SiteFooter/>
src/views/HomeView.vue  composes section components
src/components/*.vue    >= 6 focused components (Hero, Header, Footer, Features...)
src/styles/main.css     design tokens + base + utilities
backend/main.py         FastAPI app (optional but preferred): /api/health
```

## Design system (make it look expensive)
- Define **>= 10 CSS variables** in `:root`: brand colors, surface, text, muted, border, radius, shadow, max-width, spacing.
- One strong **hero**: gradient or radial glow, big clamp() H1 (`clamp(2.2rem, 6vw, 4.5rem)`), short subtitle, two CTAs (primary + ghost).
- Type scale + generous whitespace; cards with subtle border + shadow; consistent radius.
- Honor an explicit request theme: 白色背景 / white background means body background exactly `#ffffff`; otherwise default to a light, high-contrast theme for marketing/community/docs sites (dark only when the user asks or the brief implies a dark dev tool); keep AA contrast.
- 4–7 sections: hero, capabilities, three-client (desktop/Web/terminal), comparison, docs CTA, download CTA, footer.

## Interaction & motion (tasteful, not noisy)
- `transition` on hover/focus; a couple of `@keyframes` (fade-up, float).
- Reveal-on-scroll with `IntersectionObserver` (respect `prefers-reduced-motion`).
- Sticky header with scroll state; mobile hamburger menu; active nav.
- Keep JS framework-native (refs/composables); no jQuery.

## Responsive (must pass 1440 / 900 / 560)
- `<meta name="viewport" content="width=device-width, initial-scale=1.0">`.
- At least **3 `@media` breakpoints**; grids collapse to one column; text never overflows horizontally.
- No fixed pixel heights on hero/sections; use min-height + padding.

## Accessibility & SEO
- `<html lang="zh-CN">`; one `<h1>`; semantic `header/main/section/nav/footer`.
- Every `<img>` has `alt`; icon-only buttons have `aria-label`; interactive elements keyboard-focusable.
- `title`, `<meta name="description">`, `og:title/og:description/og:type`, `theme-color`.
- Ship `robots.txt` and `sitemap.xml` into `dist/`.

## FastAPI backend (when used)
- `backend/main.py` with `FastAPI(title=...)`, `CORSMiddleware`, `GET /api/health -> {"status":"ok"}`.
- Keep it import-safe and dependency-light; pin `requirements.txt`.
- Never hard-code secrets; read from env.

## Mandatory verification (do this, don't claim it)
```bash
npm install
npm run build
ls dist/index.html
# serve the way nginx will (sub-path), then check index + one asset:
python3 -m http.server 8199 --bind 127.0.0.1 --directory . &   # or a subpath-aware server
# better: verify with the project's own preview at the real base, then:
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8199/<subpath>/index.html
```
Then confirm, with evidence:
1. `dist/index.html` exists and references resolve (no 404 asset).
2. Screenshots at **1440x900** and **430x900** via `web_screenshot` on the built `dist/index.html` AND — once served — on the **deployed URL** (`web_screenshot(url="http://127.0.0.1:<port>/…")`). The result is a text contract, not just a PNG: require `"render_ok": true`, i.e. `render_check.hidden_text_blocks == 0`, `hidden_samples` empty, `script_errors`/`console_errors` empty, `visible_chars > 0`. Any hidden block, script error or near-empty page is a blank-site bug — fix it before finishing (never ship `.reveal { opacity: 0 }` visibility gating; content must be visible at first paint without JS).
3. No console errors / no horizontal overflow.
4. If FastAPI is used: `/api/health` returns 200.

## Visual composition — "designed", not merely "clean" (apply ALL)
These are the concrete gaps that separate a premium hero from a flat one. A model that only follows the design-system section still tends to produce a flat card + empty space; forbid that.

1. **Layered hero (depth, not one flat mockup).** Put a main product mockup (terminal/dashboard) and **2–3 floating cards that overlap its edges**. Each floating card MUST have: a rounded **icon tile** (tinted bg, 20–40px, consistent stroke icon), a **bold 1-line title**, and ONE muted caption. Do NOT use thin text-only pills for these.
   - e.g. 「三端实时同步 / 桌面·Web·终端」「私有化部署 / 数据不出内网」「多模型路由 / 自动选择最优」.
2. **Fill the first viewport — no dead space.** The hero must end with a **value band** (metrics row OR a supported-model/tool logo wall such as Claude·GPT·DeepSeek·Gemini·Qwen·GLM·Llama·Kimi, or a trust strip). Never let the hero bottom be a large empty block.
3. **Strong metric typography.** Stat numbers are large (`clamp(2rem, 4vw, 3rem)`), accent-colored or gradient, weight 800; the caption below is ONE short line (≤ 6 汉字), muted, no wrapping to two lines. Keep 3–4 metrics evenly spaced.
4. **ONE primary CTA per area.** Header: a single primary (gradient/solid) button — do not put two equal-weight buttons in the header. Hero: one primary + one ghost. Put a small icon (arrow/download) inside the primary.
5. **Accent cohesion.** Use ONE accent gradient (≤ 2 hues) across: logo mark, primary CTA, the key H1 word, active nav, stat numbers, icon tiles. If an element is "important", it wears the accent; everything else is neutral.
6. **Two-tone H1.** Neutral first line + accent/gradient second line (or accent span). `font-size: clamp(2.4rem, 6vw, 4.6rem)`, `line-height:1.05`, `letter-spacing:-0.02em`, weight 800.
7. **Surface depth.** Panels = rgba surface + 1px border + soft shadow + inner top highlight; background = base + radial spotlight/vignette + very subtle grid/dot texture. Avoid flat pure #000 panels.
8. **Micro-details.** status chips with a dot, hairline dividers, icon tiles, 8px spacing scale, section padding 96–128px desktop / 56–72px mobile. No internal vertical gaps > 120px.

**Anti-patterns (auto-fail the visual review):** a single flat mockup with no floating cards; hero ending in empty space; two equal primary buttons in the header; text-only floating pills instead of icon cards; wrapped multi-line stat captions; accent used on only one element.

## Robustness: content must be visible without JS (no scroll-gated reveal)
A page that is blank in the middle because an animation never fired is a **FAILED delivery**. Hard rules:

- **Forbid visibility gating.** Never put `opacity: 0` (or `visibility:hidden`) on sections/cards as a resting or "pre-reveal" state. Never add a `.reveal-ready` / `.is-visible` / `.is-in` gate that hides content until JS or scroll — this applies to **any** selector form: `.reveal`, `[data-reveal]`, `[data-animate]`, etc. This is the #1 cause of an empty page. A mount hook or `nextTick(setupObserver)` that calls `document.querySelectorAll(...)` still fires before Vue Router's async initial route mounts, so the observer sees zero nodes and the whole page stays at `opacity: 0`; only `router.isReady()`/per-element refs would work, and not gating visibility is simpler and safer.
- **Allowed motion = transform only, always visible.** Content must be visible at first paint with NO JavaScript. Decorative motion may use a CSS animation that keeps opacity at 1:
  ```css
  .card { opacity: 1; transform: none; }
  @media (prefers-reduced-motion: no-preference) {
    .card { animation: rise .5s ease both; }
    @keyframes rise { from { transform: translateY(10px); } to { transform: none; } }
  }
  ```
  Do NOT use IntersectionObserver to control visibility. If you want scroll-linked motion, use `animation-timeline: view()` as pure enhancement; content stays visible without it.
- **Brand lockup (CJK + Latin):** stacked「中文 / Latin」must use `line-height: 1.2–1.3` and a 2–4px gap, letter-spacing ≤ 0.16em; the two lines must never overlap. A single baseline-aligned line is also fine. Verify at 100% and 125% zoom.
- **Verify with a full-page screenshot** (height ≥ 5000) taken right after load: every section must be visible, with no long empty band between hero and footer. If you cannot run a browser, at minimum confirm the built CSS contains no `opacity: 0` rule on content containers.

## Layout overflow gate & delivery contract
- Run `web_screenshot` (default responsive probe 1440/1024/768/390); require `render_ok: true`, zero `hidden_text_blocks`, zero console/script errors, and `overflow_x <= 1px` at every width. Use `repeat(2, minmax(0, 1fr))`, `min-width: 0` on grid/flex children, wrap long code/URLs; body `overflow-x: hidden` is not a fix.
- Serve on `127.0.0.1` with a unique port in 20000–60999, write `deploy-info.json` (`url/host/port/pid/health_url/status/start_command`), verify HTTP 200 + PID alive, and keep it running. Run `web_smoke` (`app_type: "site"` or auto) against the served URL before finishing.
- Production static serving: enable gzip/brotli for HTML/JS/CSS/SVG/JSON/XML, `Cache-Control: public, max-age=31536000, immutable` for hashed `/assets/*` and `no-cache` for HTML (`web_delivery_kit` provides `static-server.mjs`); FastAPI apps should add `GZipMiddleware` and immutable cache headers for `/assets`. Verify on the live URL with curl/HEAD that `/assets/*.js` returns compression + immutable. Unknown `/api/*` routes must return HTTP 404 JSON (never SPA HTML fallback). Ship `README.md`, `requirements.txt` (for Python apps), runnable `tests/selftest.py` (plus node self-test when static), and keep every source file under 1200 lines.
- For realtime/voice/streaming apps, follow `web-realtime-app.md` (WebSocket/SSE events, state machine, approval/cancel/history, Windows-safe ASR temp files); for tool UIs follow `web-product-ui.md` instead of a landing-page shell.

## Definition of done
A reviewer can open the public sub-path URL and see a polished, responsive, accessible site whose CSS/JS all return 200, with consistent branding across pages, and (if present) a working `/api/health`. Anything less is not delivered.
