---
name: web-product-ui
title: Product / Tool UI Information Architecture
description: Design tool-like web apps and dashboards (cockpits, consoles, workspaces) with clear state coverage, density, accessibility and delivery surfaces instead of landing-page shells.
kinds: dev
triggers: 工作台,控制台,驾驶舱,工具类,仪表盘,dashboard,console,workspace,cockpit,任务面板,状态机,管理后台,产品界面,UI优化
version: 1.0.0
---

## When this applies
The deliverable is a product/tool UI (agent cockpit, task workbench, console, dashboard, admin/productivity app), not a marketing/landing page. For realtime voice/event apps also follow `web-realtime-app.md`.

## Hard rule: tool UI ≠ landing page
Do not ship a large hero headline + decorative gradient cards as the main interface of a tool. The first screen should let a user **do the job**: primary input/controls, current state, and the result/history area visible without scrolling.

## Information architecture checklist
- App shell: sidebar/nav (if needed) + top bar with title, connection/status chips, primary actions.
- Primary workspace: one clear focal area (conversation, editor, canvas, task panel). Secondary panel for details/history/settings.
- Empty / loading / error / disabled / offline / completed states are explicitly designed, not omitted.
- Destructive/async actions show progress, allow cancel, and confirm or allow undo where appropriate.
- Modals/drawers have focus handling, Escape close, backdrop click rules and scroll lock; do not nest them deeply.
- Lists have pagination/virtualization or infinite scroll with stable keys; long text wraps instead of widening the layout.

## Visual system
- Use design tokens (`:root` vars) for brand/surface/border/ink/muted/good/warn/bad/radius/shadow/max-width.
- Comfortable density for tools: consistent 4/8px spacing scale, 13–15px body text, clear hierarchy with weight/contrast rather than borders everywhere.
- Accent color is reserved for primary action / active state / key metric; neutral surfaces carry most of the UI.
- Status colors always pair with text/icon (never color alone).
- Respect `prefers-reduced-motion`; motion should be transform/opacity micro-transitions, never visibility-gated content.

## Interaction & state coverage (definition of ready)
Minimum interaction states for an async tool:
1. idle / ready
2. busy / streaming / running (with phase + elapsed or progress)
3. waiting for approval / user input (dedicated card, not just disabled button)
4. success / done (summary + delivery info)
5. error (reason + retry path)
6. cancelled / stopped (resume or restart path)
Keyboard: tab order follows visual order, Enter/Space activate controls, Esc cancels/closes, focus rings visible.
Accessibility: exactly one `<h1>` (can be visually hidden if app-like), landmark regions, `aria-label` on icon-only buttons, alt text on images, labels tied to inputs.

## Component decomposition
Split into focused components (`AppShell`, `TopBar`, `StatusChip`, `TaskPanel`, `ApprovalCard`, `HistoryDrawer`, `SettingsModal`, `DeliveryCard`, `EmptyState`, `ErrorState`). Keep data/state logic in a store/composable; components render and emit. Reuse one card/button/input primitive rather than re-styling inline in every component.

## Layout safety (automatic gates)
- Grid/flex children: `minmax(0, 1fr)` + `min-width: 0`; long paths/URLs/code use `overflow-wrap:anywhere` / `word-break:break-word`; code blocks manage overflow locally.
- No fixed widths > 100vw; avoid `body { overflow-x:hidden }` as a cover-up.
- Verify with `web_screenshot` default multi-viewport probe (1440/1024/768/390): `render_ok:true`, `overflow_x<=1px`, no offenders, no console/script errors, hidden text blocks 0.
- `web_audit` must not report layout anti-patterns (bare `1fr` + `white-space:pre` + missing `min-width:0`).

## Delivery surface
When the task ends, the UI must surface delivery information persistently: verified URL, running/stopped state, start command, manifest path, verified/unverified items. Prefer a fixed DeliveryCard at the end of the conversation/workspace and a header status chip; never rely only on a sentence the model happened to write.

## Definition of done
- `web_screenshot` multi-viewport passes with zero layout/console issues.
- Core happy path smoke (`web_smoke` or app-specific test) passes; failure states are testable.
- No unlabeled icon buttons, no missing h1, no horizontal overflow at 390px.
- Component files are reasonably split; state changes have visible UI feedback within 1s.
