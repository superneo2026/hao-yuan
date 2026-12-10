---
name: web-app-vue
title: Vue3 + FastAPI Full-Stack Site Delivery
description: Build a premium, deployable Vue3 (Vite) site with an optional FastAPI backend, correctly hosted under an arbitrary sub-path, and verify it end-to-end before finishing.
kinds: dev
triggers: vue3,vue,vite,前端,前端开发,单页应用,spa,官网,主站,文档站,站点,页面,落地页,fastapi,全栈,部署,响应式,设计系统,构建,build
version: 1.0.0
---

## When this applies
The user asks for a website / landing page / official site / docs site, especially with **Vue3**, **Vite**, **SPA**, **FastAPI**, or a deployment URL that contains a **sub-path** (e.g. `/testing/haoyuan-site/…/{timestamp}/`). If a reference page is explicitly provided, `web-delivery` fidelity rules win over the default theme below.

## Non-negotiable deployment contract (the #1 failure we fix)
A site is only "done" when it works at the exact public sub-path, not just on `localhost/`.

1. Set a **relative bundler base** so hashed assets resolve under any sub-path:
   ```js
   // vite.config.js
   import { defineConfig } from 'vite'
   import vue from '@vitejs/plugin-vue'
   export default defineConfig({ base: './', plugins: [vue()], build: { outDir: 'dist' } })
   ```
   An explicit base equal to the public sub-path (e.g. `base: '/testing/haoyuan-site/haoyuan/<ts>/'`) is also correct. **Never leave the default `base: '/'`** — it makes `/assets/…` 404 under a sub-path.
2. Use a **hash router** (`createWebHashHistory()`) for a static sub-path deploy, or `createWebHistory(import.meta.env.BASE_URL)` only when the server provides SPA fallback. Hash routing is the safe default.
3. Output must be built to `dist/` and be world-readable (`0644` files, `0755` dirs).
4. After build, the built `dist/index.html` must **not** contain absolute `src="/assets"` / `href="/assets"` references when deployed under a sub-path. Check it:
   ```bash
   grep -nE '(src|href)="/(assets|favicon)' dist/index.html && echo "SUBPATH RISK" || echo "ok: relative/explicit base"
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
- Prefer a dark, high-contrast theme for an AI/dev product; keep AA contrast.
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
2. Screenshots at **1440x900** and **430x900** via `web_screenshot` (use the built page); layout is not broken.
3. No console errors / no horizontal overflow.
4. If FastAPI is used: `/api/health` returns 200.

## Definition of done
A reviewer can open the public sub-path URL and see a polished, responsive, accessible site whose CSS/JS all return 200, with consistent branding across pages, and (if present) a working `/api/health`. Anything less is not delivered.
