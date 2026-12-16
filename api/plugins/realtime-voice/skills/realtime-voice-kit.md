---
name: realtime-voice-kit
title: Realtime Voice Kit
description: Realtime voice conversation app with CPU KWS/ASR/TTS readiness, idempotent user messages and white theme.
kinds: dev
triggers: 实时对话,语音,ASR,TTS,唤醒词,KWS,麦克风,会话,WebSocket,光球,白底
version: 1.1.0
---

## Install the kit first (mandatory)
Call `realtime_voice_kit` (`action=info` then `action=install` target `.`) for the model manager, idempotent store, white theme CSS, `API_CONTRACT.md` and `tests/selftest.py` template. Keep the kit's API contract below unless the user explicitly requires different paths.

## Non-negotiable gates
- **No duplicate user messages**: send `client_msg_id` from client with optimistic `local-*` message; backend persists and echoes `client_msg_id` on `message.saved`; frontend merges by `client_msg_id` or latest pending user message instead of appending. Playwright: unique text appears exactly once before and after refresh.
- **KWS ready**: deploy sherpa-onnx kws zipformer wenetspeech 3.3M files (`encoder-*.onnx`, `decoder-*.onnx`, `joiner-*.onnx` — int8 accepted, `tokens.txt`, `keywords.txt` with the wake phrase) inside a visible top-level `models/` directory under the single project root (NOT a hidden `.models/`). `/api/health` must return `engines.kws.status="ready"`, `engines.kws.wake_ready=true`, `engines.kws.backend="sherpa-onnx-kws"`; verify a wake event over WS.
- **ASR/TTS on CPU**: `iic/SenseVoiceSmall` and Edge-TTS. Store the ASR files in a directory literally named `models/SenseVoiceSmall/` and name the ONNX model file `model.onnx` (e.g. `models/SenseVoiceSmall/model.onnx`, `tokens.txt`) — do NOT leave it only at `models/asr/model.int8.onnx`. `/api/health` reports `engines.asr` and `engines.tts` objects with ready state; no GPU required.
- **Pure white theme**: `--bg: #ffffff`, body computed background exactly `rgb(255, 255, 255)` (do not use gray/blue-tinted body backgrounds); use light gray surfaces and borders for hierarchy.
- **Accessibility & semantics**: one semantic `<h1>` (e.g. 豪源实时对话), `<main>` and `<section>` landmarks, `aria-live` transcript, 390x844 `overflowX == 0`, visible plan/tool/approval/delivery panels with text labels.
- **API contract (see kit `API_CONTRACT.md` and `tests/selftest.py`)**:
  - `GET /api/health` → 200 JSON with `engines.kws.wake_ready/status`, `engines.asr`, `engines.tts`.
  - `GET /api/settings` → 200; `PUT /api/settings` with `{"theme":"white"}` → 200/201.
  - `POST /api/sessions` with `{"title": "..."}` → 200/201 JSON containing an `id` either at top level or under `data.id` (`{"code":200,"data":{"id":...}}`); `GET /api/sessions` → 200 list.
  - `POST /api/chat` accepts JSON `{"message"/"text", "client_msg_id", "session_id"}`, rejects blank/whitespace-only message with HTTP 400/422, echoes `client_msg_id` in the response body, and returns immediately (200/202) while the HaoYuan run progresses over WS — never block the HTTP request until the model finishes. Repeating the same `client_msg_id` is idempotent (no duplicate user message, returns 200/202/409 with the same id).
  - `POST /api/asr` handles BOTH multipart `file` WAV upload (returns non-empty `text`) and JSON `{"audio": ""}` (empty → 400/422) on the same route by inspecting Content-Type.
  - `POST /api/tts` accepts JSON `{"text": "..."}` and returns 200/201 audio (or JSON audio reference) consistently, with cache hits on repeats.
  - `WS /ws/live` sends a greeting/hello message on connect and streams wake/chat/tool/approval/delivery events.
- **Production serving & performance**: enable gzip/brotli for HTML/JS/CSS/JSON/SVG/XML (`GZipMiddleware` for FastAPI), serve hashed `/assets/*` with `Cache-Control: public, max-age=31536000, immutable` and HTML with `no-cache`; build with Vite default `base: '/'` when serving at the loopback root (`http://127.0.0.1:<port>/`) so `dist/index.html` references `/assets/...` absolutely (do NOT use `./` unless deployed under a sub-path). Verify with HEAD/curl on the live URL that `GET /assets/<hashed>.js` actually returns `Content-Encoding: gzip`/`br` and `Cache-Control: ...immutable`. Ship root `requirements.txt` and `README.md`; keep every source file under 1200 lines. Unknown `/api/*` routes MUST return HTTP 404 JSON (never SPA HTML fallback).
- **Selftest**: copy `tests/selftest.py` (≥25 checks covering health shape, KWS status, settings GET/PUT, session create/list, empty message rejection, chat + `client_msg_id` echo/idempotency, ASR x3, TTS cache, WS hello, SPA fallback, unknown route 404) and run it against the deployed URL; include results in `deploy-info.json`. Ship `README.md`.
