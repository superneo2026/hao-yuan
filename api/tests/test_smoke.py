from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from tools import smoke


class _StubHandler(BaseHTTPRequestHandler):
    asr_status = 200
    asr_body = {"text": "hello smoke", "engine": "stub"}

    def _json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        if self.path.startswith("/api/health"):
            self._json(200, {"status": "ok"})
        elif self.path.startswith("/openapi.json"):
            self._json(
                200,
                {
                    "paths": {
                        "/api/health": {"get": {}},
                        "/api/asr": {"post": {}},
                    }
                },
            )
        elif self.path.startswith("/api/"):
            self._json(404, {"detail": "not found"})
        else:
            body = b"<!doctype html><html><body><h1>site</h1></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        if self.path.startswith("/api/asr"):
            self._json(self.asr_status, self.asr_body)
        else:
            self._json(404, {"detail": "not found"})

    def log_message(self, *args):
        pass


def _serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/"


def test_make_test_wav_is_valid_non_empty_riff():
    wav = smoke.make_test_wav()
    assert wav[:4] == b"RIFF"
    assert len(wav) > 16000


def test_realtime_smoke_passes_health_and_asr():
    server, base = _serve(_StubHandler)
    try:
        report = asyncio.run(smoke.run_app_smoke("realtime", base, timeout=4, require_ws=False))
    finally:
        server.shutdown()
        server.server_close()
    assert report["ok"] is True, report
    assert report["verified"]["asr"] == 200
    assert any(item["name"] == "asr" and item["ok"] for item in report["checks"])


def test_realtime_smoke_fails_on_asr_500():
    class _FailAsr(_StubHandler):
        asr_status = 500
        asr_body = {"detail": "WinError 32"}

    server, base = _serve(_FailAsr)
    try:
        report = asyncio.run(smoke.run_app_smoke("realtime", base, timeout=4, require_ws=False))
    finally:
        server.shutdown()
        server.server_close()
    assert report["ok"] is False
    assert any("asr" in issue.lower() for issue in report["issues"])


def test_site_smoke_checks_page():
    server, base = _serve(_StubHandler)
    try:
        report = asyncio.run(smoke.run_app_smoke("site", base, timeout=4))
    finally:
        server.shutdown()
        server.server_close()
    assert report["ok"] is True, report
    assert any(item["name"] == "page" and item["ok"] for item in report["checks"])
