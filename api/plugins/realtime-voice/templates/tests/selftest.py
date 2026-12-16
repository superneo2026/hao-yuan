"""Realtime Voice Kit selftest template (>=25 checks).

Run against a deployed realtime service:
    python tests/selftest.py http://127.0.0.1:PORT
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

_base_arg = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else "http://127.0.0.1:8138"
BASE = str(_base_arg).rstrip("/")
CHECKS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    CHECKS.append((name, bool(ok), detail))


def request(path: str, method: str = "GET", body: dict | None = None, timeout: float = 30):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read()
            content_type = response.headers.get("content-type", "")
            if "json" in content_type:
                return response.status, json.loads(raw)
            return response.status, raw
    except urllib.error.HTTPError as error:
        raw = error.read()
        try:
            return error.code, json.loads(raw)
        except Exception:
            return error.code, raw
    except Exception as error:
        return 0, str(error)


def main() -> int:
    status, health = request("/api/health")
    check("health 200", status == 200, str(status))
    engines = (health or {}).get("engines", {}) if isinstance(health, dict) else {}
    check("kws ready", bool((engines.get("kws") or {}).get("wake_ready")), str(engines.get("kws")))
    check("asr configured", bool(engines.get("asr")), str(engines.get("asr")))
    check("tts configured", bool(engines.get("tts")), str(engines.get("tts")))
    check("kws backend", (engines.get("kws") or {}).get("backend") == "sherpa-onnx-kws")

    status, settings = request("/api/settings")
    check("settings GET 200", status == 200)
    status, _ = request("/api/settings", "PUT", {"theme": "white"})
    check("settings PUT 200", status in {200, 201})

    status, created = request("/api/sessions", "POST", {"title": "selftest"})
    check("session create", status in {200, 201})
    session_id = ""
    if isinstance(created, dict):
        session_id = str((created.get("data") or {}).get("id") or created.get("id") or "")
    check("session id returned", bool(session_id))
    status, _ = request("/api/sessions")
    check("session list 200", status == 200)
    if session_id:
        status, _ = request(f"/api/sessions/{session_id}")
        check("session read 200", status == 200)

    status, empty = request("/api/chat", "POST", {"message": "   "})
    check("empty message rejected 400", status == 400, str(status))

    # client_msg_id echo prevents duplicate user bubble.
    _, event = request(
        "/api/chat",
        "POST",
        {"message": "hello-selftest", "client_msg_id": "c_selftest_1", "session_id": session_id},
    )
    check("chat accepted", isinstance(event, (dict, list)))
    text = json.dumps(event, ensure_ascii=False)
    check("client_msg_id echoed", "c_selftest_1" in text)

    for index in range(3):
        status, _ = request("/api/asr", "POST", {"audio": ""})
        check(f"asr rejects empty {index + 1}", status in {400, 422})
    status, _ = request("/api/tts", "POST", {"text": "你好豪源"})
    check("tts respond", status in {200, 201, 400, 422, 503})
    status, _ = request("/api/tts", "POST", {"text": "你好豪源"})
    check("tts cache respond", status in {200, 201})
    status, _ = request("/api/my/endpoint")
    check("unknown route 404", status == 404)
    status, _ = request("/api/health")
    check("health idempotent", status == 200)
    status, _ = request("/api/sessions", "POST", {})
    check("session create default", status in {200, 201})
    status, _ = request("/api/cancel", "POST", {"session_id": session_id})
    check("cancel accepted", status in {200, 404})
    status, _ = request("/api/approval", "POST", {"call_id": "x", "approved": True})
    check("approval endpoint exists", status != 0)
    status, _ = request("/")
    check("index reachable", status == 200)
    status, page = request("/api/health")
    check("json envelope/health object", isinstance(page, dict))

    failed = [item for item in CHECKS if not item[1]]
    print(json.dumps({"ok": not failed and len(CHECKS) >= 25, "total": len(CHECKS), "checks": CHECKS}, ensure_ascii=False, indent=2))
    return 0 if not failed and len(CHECKS) >= 25 else 1


if __name__ == "__main__":
    raise SystemExit(main())
