---
name: web-delivery
title: High-Quality Web Delivery
description: Build polished, responsive HTML deliverables with a coherent design system, faithfully following any reference page.
kinds: dev
triggers: 网页,页面,站点,文档,可视化,大屏,落地页,设计系统,响应式,html,css,参考,格式,样式,仿照,模板
version: 1.4.0
---

## Reference first (mandatory when a reference exists)
If the request says "参考 / 参照 / 仿照 / 保持这个格式 / 同样的风格", or gives a path to an existing page:

1. Never build from memory. Call `reference_digest` on the reference file before writing anything.
2. Treat the digest as a contract: reuse its palette, font stack, max-width, breakpoints, component vocabulary, nav pattern, section order, and interactions (sticky nav, scroll spy, login gate, animated SVG, etc.).
3. If reference styles are inline, reuse the digest's copy-ready CSS block verbatim instead of paraphrasing class names.
4. The reference wins over the built-in scaffold. Do not call `web_scaffold` when the user asked to follow a reference.
5. When porting large blocks, copy the structure in small chunks (`write_file` skeleton, then `apply_patch`), never paraphrase the design into a different theme.

## In-place edit fidelity (mandatory when the target exists)
If the output file already exists, it is an in-place edit, not a fresh design:

1. Keep the existing palette, font stack, theme mode, layout width, breakpoints, component classes, section order and script/export behavior unchanged.
2. Change only the content the user asked for. Do not re-theme, restructure, renumber, rename, or "improve" the page on your own initiative.
3. Run `reference_compare` against the reference (or the current file before editing) and require high fidelity. A redesign is a failure, not a bonus.

## Document audience
For outward-facing documents (resume/CV, cover letter, proposal, report), write for the stated audience only. Do not add internal prep material such as interview Q&A, "高频追问与回答要点", JD-matching walkthroughs or interview talking points unless the user explicitly requests them.

## Scaffold only when there is no reference
If no reference page is given, call `web_scaffold` to copy the built-in design system. Every page links `assets/style.css` and `assets/app.js`.

## User requirements first
The user's explicit constraints override these defaults: if they name an output directory (e.g. `前端目录 web`), required page sections (e.g. Hero、产品能力、三端体验、竞品对比…), white background or pure-static delivery, honor them literally and verify each one before finishing. Do not add unrequested sections solely to satisfy a generic checklist.

## Visual hierarchy
One hero, one clear H1, a compact top navigation, and 3-6 content sections. Use whitespace and type scale instead of borders everywhere.

## Responsive
Define breakpoints at 900px and 560px. Avoid fixed heights. Tables must scroll horizontally on mobile.

## Accessibility
Every image needs alt text. Do not use color alone to convey meaning. Keep contrast strong.

## Web root
Output must be `0644` (nginx returns 403 on `600`). Verify the public URL returns 200 after the final edit.

## Layout overflow gate (code-enforced)
Run `web_screenshot` with its default multi-viewport probe (1440/1024/768/390). It returns `overflow_x`, `overflow_offenders`, `viewports`, `advisories`, and `render_ok`. Require `render_ok: true` and `overflow_x <= 1px` at every viewport. Fix layout causes, not symptoms:
- Grid columns: `grid-template-columns: repeat(2, minmax(0, 1fr))` (never bare `1fr 1fr` for content that can be long).
- Grid/flex children: `min-width: 0; max-width: 100%`.
- `code`/pre blocks: `white-space: pre-wrap; overflow-wrap: anywhere; max-width: 100%` or local `overflow-x: auto`.
- Long URLs/paths: `overflow-wrap: anywhere; word-break: break-word`.
- Never rely on `body { overflow-x: hidden }` to mask a 2000px child; `web_audit` flags bare 1fr + `white-space: pre` without `min-width: 0`.

## Delivery contract (running service + deploy-info.json)
When serving the result, bind `127.0.0.1` on a unique port in **20000–60999**, verify HTTP 200 and PID alive, and write `deploy-info.json` in the output root with `url`, `host`, `port`, `pid`, `health_url`, `status`, `start_command`, `started_at`. Keep the service running after verification unless the user requested a preview; never invent a preview port as the delivery URL. Run `web_smoke` against the served URL (site/discussion/realtime) and include failures in your fix loop. The runtime persists a deterministic delivery summary with the verified URL and manifest path.

## Audit and fidelity check
Call `web_audit` after writing and fix every structural issue. When a reference exists, call `web_audit` with the `reference` path (or `reference_compare`) and fix palette, mode, breakpoint, and component drift before finishing. If the page contains factual claims or benchmark numbers, run `doc_consistency` (with the baseline project when available) and fix every contradiction. Check 1440 / 1000 / 900 widths for horizontal overflow. For visual delivery, call `web_screenshot` at 1440x900 and 430x900 (use `full_page` or height>=6000 for long reports); open the PNG artifacts in the UI. `web_screenshot` also returns `render_check` (headless DOM probe after load+scroll): require `render_ok: true` — `hidden_text_blocks == 0`, no `script_errors`/`console_errors`, `visible_chars > 0`. A blank or partially hidden page (content left at `opacity:0`/`visibility:hidden` behind a scroll/JS reveal — class `.reveal` or attribute `[data-reveal]`) must be fixed before finishing; never gate visibility on IntersectionObserver, and do not rely on `nextTick` to observe router-rendered content. If a vision model or Qwen-VL sidecar is configured, call `describe_image` on the screenshot for a text description; if it returns the "multimodal not configured" notice, fall back to the static `web_audit` checks and human review.
