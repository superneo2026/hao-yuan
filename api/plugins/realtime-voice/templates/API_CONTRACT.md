# Realtime Voice Kit API Contract

All JSON endpoints return either the platform envelope `{"code": 200, "data": ...}` or a top-level object; `POST /api/sessions` must expose the session id at `data.id` or top-level `id`.

| Method | Path | Request | Success response |
|---|---|---|---|
| GET | `/api/health` | — | `{"status":"ok","engines":{"kws":{"status":"ready","wake_ready":true,"backend":"sherpa-onnx-kws"},"asr":{...},"tts":{...}}}` |
| GET | `/api/settings` | — | 200 JSON settings object |
| PUT | `/api/settings` | `{"theme":"white"}` (any partial settings) | 200/201 saved settings |
| POST | `/api/sessions` | `{"title":"..."}` (empty body allowed) | 200/201 with `id` (top-level or `data.id`) |
| GET | `/api/sessions` | — | 200 list of sessions |
| GET | `/api/sessions/{id}` | — | 200 session detail |
| POST | `/api/sessions/{id}/messages` | `{"message"/"text", "client_msg_id"}` | 200/202; message includes `client_msg_id` |
| POST | `/api/chat` | `{"message"/"text", "client_msg_id", "session_id"}` | **returns immediately** (200/202) with `client_msg_id` echoed and the message persisted/enqueued; run progress streams over WS; blank message → 400/422; duplicate `client_msg_id` idempotent (200/202/409, same id, no second user message) |
| POST | `/api/asr` | multipart `file` WAV **or** JSON `{"audio": base64}` (inspect Content-Type on one route) | 200 `{"text": "..."}`; empty/blank audio (`{"audio": ""}`) → 400/422 |
| POST | `/api/tts` | `{"text":"...", "voice"?: "..."}` | 200/201 `audio/wav` bytes or JSON with audio URL/data; cached on repeat |
| POST | `/api/sessions/{id}/cancel` | — | 200/404 |
| WS | `/ws/live` | — | greeting/hello on connect; events: `kws.state`, `wake.detected`, `message.saved`, plan/tool/approval/delivery events |

## Model layout (visible, not hidden)

```
models/
  sherpa-onnx-kws-zipformer-wenetspeech-3.3M-2024-01-01/   (or flat models/kws/)
    encoder-*.onnx  decoder-*.onnx  joiner-*.onnx  tokens.txt
    keywords.txt                # wake phrase, e.g. 你好豪源
  SenseVoiceSmall/
    model.onnx                  # REQUIRED: directory name SenseVoiceSmall + file model.onnx
    tokens.txt
```

Ship root `requirements.txt` and `README.md`. Unknown `/api/*` paths return HTTP 404 JSON (not SPA HTML). Hashed `/assets/*` responses must include `Cache-Control: public, max-age=31536000, immutable` plus gzip/br compression; HTML uses `no-cache`. At a loopback-root deployment build Vite with default `base: '/'` so `dist/index.html` references `/assets/...` absolutely (use `./` only for sub-path deployment). Keep every source file under 1200 lines.

## UI contract
- body background exactly `#ffffff`; one semantic `<h1>`; `<main>`/`<section>` landmarks; `aria-live="polite"` transcript region.
- Visible panels for plan, tool calls, approvals and delivery summary.
- `client_msg_id` optimistic merge: unique user text appears once before and after refresh.
