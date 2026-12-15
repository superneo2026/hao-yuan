---
name: web-realtime-app
title: Realtime Voice & Event-Driven Cockpit App
description: Build deployable realtime voice/agent cockpits with WebSocket/SSE events, explicit state machines, approval/cancel/history flows, safe audio temp handling, warmup status and verifiable delivery.
kinds: dev
triggers: 实时对话,实时语音,语音对话,豆包,realtime,voice,asr,tts,唤醒,websocket,ws,sse,流式,任务驾驶舱,cockpit,审批,打断
version: 1.0.0
---

## When this applies
The user asks for a realtime voice chat, agent cockpit, live task dashboard, streaming/event-driven tool, or anything where UI state changes while work is running. This skill overrides the landing-page defaults in `web-app-vue`: a realtime tool is a **cockpit**, not a marketing page with a microphone.

## Non-negotiable architecture (do not ship a 500ms polling demo)
1. **Push transport:** use WebSocket (`/ws/live` or `/ws`) or SSE for server→client events. A `setInterval(..., 500)` polling loop is only acceptable as a reconnect fallback, never the primary channel.
2. **Event schema + normalization:** backend emits typed events, e.g.
   - `hello` / `config` (connection ready, engines + warmup state)
   - `session.set.ack`, `message.delta`, `message.saved`
   - `task.plan`, `task.tool.start`, `task.tool.end`, `task.artifact`
   - `approval.required`, `approval.resolved`, `task.cancel`, `task.summary`, `done`, `error`
   Normalize provider/tool events in one backend module (`events_norm.py` or equivalent); do not leak raw vendor payloads into the UI.
3. **Frontend state machine:** at minimum `idle → listening → transcribing → thinking → working → speaking`, plus `waiting_approval`, `cancelling`, `error`. Show the current state in a status chip and disable conflicting controls.
4. **Approval & cancel are real flows:** backend exposes cancel and approval resolve endpoints; frontend renders an approval card with tool name/arguments/preview and Approve/Reject buttons; cancel button sends an explicit cancel event and shows cancelled state.
5. **History & persistence:** store sessions/history server-side (JSON store or SQLite) and provide a history drawer with new-chat + empty state; restore messages/plan on refresh.
6. **Voice controls:** support press-to-talk (button + space hold) and, when available, wake-word/continuous mode. Show permission errors, model warmup progress, and degrade to text input when ASR/TTS is unavailable — never pretend speech worked.
7. **Barge-in / TTS lifecycle:** if speaking, stop audio on cancel/new speech; clean text before TTS; cache TTS by hash; surface TTS failures as dismissible warnings.

## Windows-safe audio temp handling (the link6 ASR 500 root cause)
Never do this:
```python
path = tempfile.mkstemp(suffix=".webm")[1]  # fd leaked -> WinError 32 on unlink
```
Do this instead:
```python
import os, tempfile
from pathlib import Path

fd, raw_path = tempfile.mkstemp(suffix=suffix or ".webm")
os.close(fd)
tmp_in = Path(raw_path)
tmp_out = Path(tempfile.mkstemp(suffix=".wav")[1])
os.close(fd2)  # if mkstemp used for tmp_out
```
Or use `NamedTemporaryFile(delete=False)` closed in a `with` block. Always clean up `tmp_in`/`tmp_out` in `finally` with `missing_ok=True` and tolerate `PermissionError` only after closing every handle/process (ffmpeg). Add a 10x repeated smoke test for the same WAV upload.

## Backend module layout (split early)
```
server/main.py        app factory, router registration, health, static dist
server/config.py      env, port/host, data dir, engine paths
server/hub.py         WebSocket hub, broadcast, reconnect/heartbeat, approval/cancel
server/events_norm.py normalize engine/tool events -> UI event schema
server/store.py       session/message/task snapshot persistence
server/voice.py       ASR/KWS/warmup/TTS adapters, decode helper
```
For small demos keep each file focused; avoid one 400-line file mixing ASR, TTS, proxy, routing.

## Warmup & performance budget
- Expose `/api/health` and engine/warmup state in `hello` or `/api/config`; UI shows `warming` progress, never a silent spinner.
- Load heavy ASR/KWS models lazily in background threads; expose `ready` state; cap threads/memory via env.
- Parallelize frontend bootstrap (health/config/sessions/options via `Promise.all`), cache session list, do not serialize unrelated requests.
- Keep API endpoints under ~150ms median when warm; avoid serial proxy chains on every options call.

## Ports & deployment contract
- Bind `127.0.0.1` and allocate a unique port in **20000–60999** (derive from the task nonce or bind port 0); do not hard-code 8199/3000.
- After starting the server, write `deploy-info.json` in the project root:
```json
{"url":"http://127.0.0.1:<port>/","host":"127.0.0.1","port":<port>,"pid":<pid>,
 "health_url":"http://127.0.0.1:<port>/api/health","status":"running",
 "start_command":"python server/main.py","started_at":"..."}
```
- Verify HTTP 200 + PID alive; keep the service running after verification unless the user asked for a temporary preview. Recheck `.manifest.json` is readable by the current user after any ACL tightening.

## UI blueprint (cockpit, not landing page)
- **Root layout class contract:** define the 3-column grid in CSS (e.g. `.cockpit { display:grid; grid-template-columns: 264px minmax(0,1fr) 360px; height:100dvh }`) and apply that exact class to the template root (`<div class="cockpit">`). Never define `.cockpit` in CSS while rendering `<div class="shell">`; this single mismatch collapses the cockpit into stacked full-width rows. Run `web_audit` before finishing — a `CRITICAL layout class mismatch` must be fixed.
- Top bar: title, connection chip (WS connected/reconnecting), engine/warmup chip, history button, settings button, new-chat button.
- Left/main column: voice orb/waveform + state label, chat timeline (user/assistant/system, markdown), composer with PTT + mode selector.
- Right column (or drawer on mobile): task panel with tabs/sections — plan steps, live tool calls, approval cards, artifacts/links.
- Empty/loading/error/approval/stopped states must all be designed; keyboard-focusable controls; every icon-only button has `aria-label`; exactly one `<h1>`.
- Component split: `AppShell`/`TopBar`, `VoiceStage`, `ChatTimeline`, `Composer`, `WorkPanel`, `ApprovalCard`, `HistoryDrawer`, `SettingsModal`, `StatusChip`, `DeliveryCard`.

## Design tokens & responsiveness
- Define CSS variables for palette/surface/border/radius/shadow/max-width; light theme default, high contrast.
- Grid children use `minmax(0,1fr)` + `min-width:0`; long text/URLs `overflow-wrap:anywhere`; no fixed pixel widths wider than 100vw.
- Verify 1440 / 1024 / 768 / 390: horizontal overflow must be 0 (`web_screenshot` reports `overflow_x` and offenders).

## Definition of done (mandatory evidence, never claim unverified)
1. `web_screenshot` at 1440x900 + 390x844 (or responsive default) returns `render_ok: true`: `hidden_text_blocks==0`, no console/script errors, `overflow_x<=1px`, `visible_chars>0`, and `layout_warnings` is empty (at desktop the sidebar must be a narrow column, not full-width).
2. `web_smoke` with `app_type: "realtime"` passes: `/api/health` 2xx, WAV upload to `/api/asr` 2xx with text, WebSocket `/ws/live` receives `hello`.
3. Repeat ASR WAV upload 10 times with no `WinError 32`/5xx and no leaked temp files.
4. Cancel, approval resolve, history reload, settings save all exercised with real requests; report unverified items explicitly (e.g. real microphone/echo cancellation in headless env).
5. `deploy-info.json` exists with port in 20000–60999, PID alive or explicit stopped + start command, and final reply + delivery summary show the verified URL (previews are not the main link).
