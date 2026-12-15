---
name: realtime-voice-kit
title: Realtime Voice Kit
description: Realtime voice conversation app with CPU KWS/ASR/TTS readiness, idempotent user messages and white theme.
kinds: dev
triggers: 实时对话,语音,ASR,TTS,唤醒词,KWS,麦克风,会话,WebSocket,WebSocket,光球,白底
version: 1.0.0
---

## Use the kit
Call `realtime_voice_kit` (`action=info` / `install`) for the model manager, dedup store, white theme CSS and selftest template.

## Non-negotiable gates
- **No duplicate user messages**: send `client_msg_id` from client with optimistic `local-*` message; backend persists and echoes `client_msg_id` on `message.saved`; frontend merges by `client_msg_id` or latest pending user message instead of appending. Playwright: unique text appears exactly once before and after refresh.
- **KWS ready**: deploy sherpa-onnx kws zipformer wenetspeech 3.3M files (`encoder/decoder/joiner.onnx`, `tokens.txt`, `keywords.txt` with "你好豪源") inside `models/` under the single project root. `/api/health` returns `engines.kws.status=ready`, `wake_ready=true`; verify a wake event over WS.
- **Pure white theme**: `--bg: #ffffff`, body computed background `rgb(255,255,255)`; use light gray surfaces and borders for hierarchy.
- **Accessibility**: one semantic `<h1>` (e.g. 豪源实时对话), `aria-live` transcript, 390x844 `overflowX == 0`.
- **Panels**: plan, tool call args/duration, approval card, delivery summary; cancel and approval endpoints.
- **Selftest**: at least 25 checks covering health, KWS status, settings, session CRUD, empty message 400, WS hello/ping/chat, cancel, approval, ASR x3, TTS miss/hit cache, HTTP/WS event bridge and SPA fallback.
