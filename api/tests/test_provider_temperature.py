from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from adapters.providers.deepseek import DeepSeekProvider
from configs.models import ProviderConfig

SSE_BODY = (
    'data: {"choices":[{"delta":{"reasoning_content":"think"},"finish_reason":null}]}\n\n'
    'data: {"choices":[{"delta":{"content":"你好"},"finish_reason":null}]}\n\n'
    'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
    'data: {"usage":{"prompt_tokens":3,"completion_tokens":4}}\n\n'
    'data: [DONE]\n\n'
).encode()


class _TemperatureHandler(BaseHTTPRequestHandler):
    requests: list[dict] = []

    def do_POST(self):  # noqa: N802 - http.server 约定
        length = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            payload = {}
        type(self).requests.append(payload)
        if "temperature" in payload:
            body = json.dumps(
                {"error": {"message": "invalid temperature: only 1 is allowed for this model"}}
            ).encode()
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(SSE_BODY)))
        self.end_headers()
        self.wfile.write(SSE_BODY)

    def log_message(self, *args):
        pass


def test_provider_retries_without_temperature():
    _TemperatureHandler.requests = []
    server = HTTPServer(("127.0.0.1", 0), _TemperatureHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    conf = ProviderConfig(
        name="kimi",
        base_url=f"http://127.0.0.1:{server.server_address[1]}",
        models=["kimi-k3.1-pro"],
        default_model="kimi-k3.1-pro",
        api_key="sk-test",
        supports_thinking=False,
    )

    async def run() -> dict:
        provider = DeepSeekProvider()
        events = []
        try:
            async for event in provider.stream(
                [{"role": "user", "content": "hi"}], [], conf, "kimi-k3.1-pro", ""
            ):
                events.append(event)
        finally:
            await provider.aclose()
        return next(event for event in events if event.get("type") == "message")

    try:
        message = asyncio.run(run())
    finally:
        server.shutdown()
    assert message["message"]["content"] == "你好"
    assert message["message"]["reasoning_content"] == "think"
    assert len(_TemperatureHandler.requests) == 2
    assert "temperature" in _TemperatureHandler.requests[0]
    assert "temperature" not in _TemperatureHandler.requests[1]


class _ThinkingHandler(BaseHTTPRequestHandler):
    requests: list[dict] = []

    def do_POST(self):  # noqa: N802 - http.server 约定
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"{}")
        type(self).requests.append(payload)
        messages = payload.get("messages") or []
        thinking = payload.get("thinking") or {}
        if thinking.get("type") == "enabled" and any(
            item.get("role") == "assistant" and "reasoning_content" not in item
            for item in messages
        ):
            body = json.dumps(
                {"error": {"message": "The `reasoning_content` in the thinking mode must be passed back to the API."}}
            ).encode()
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(SSE_BODY)))
        self.end_headers()
        self.wfile.write(SSE_BODY)

    def log_message(self, *args):
        pass


def test_thinking_mode_backfills_empty_reasoning_content_for_assistant():
    _ThinkingHandler.requests = []
    server = HTTPServer(("127.0.0.1", 0), _ThinkingHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    conf = ProviderConfig(
        name="deepseek",
        base_url=f"http://127.0.0.1:{server.server_address[1]}",
        models=["deepseek-flash"],
        default_model="deepseek-flash",
        api_key="sk-test",
        supports_thinking=True,
    )
    messages = [
        {"role": "user", "content": "hi"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "read_file", "arguments": "{}"},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": "ok"},
        {"role": "user", "content": "continue"},
    ]

    async def run():
        provider = DeepSeekProvider()
        try:
            events = []
            async for event in provider.stream(messages, [], conf, "deepseek-flash", "low"):
                events.append(event)
            return events
        finally:
            await provider.aclose()

    try:
        events = asyncio.run(run())
    finally:
        server.shutdown()
    assert any(event.get("type") == "message" for event in events)
    assert len(_ThinkingHandler.requests) == 1
    sent = _ThinkingHandler.requests[0]["messages"]
    assistant = next(item for item in sent if item["role"] == "assistant")
    assert assistant["reasoning_content"] == ""


def test_thinking_mode_drops_empty_assistant_history():
    _ThinkingHandler.requests = []
    server = HTTPServer(("127.0.0.1", 0), _ThinkingHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    conf = ProviderConfig(
        name="deepseek",
        base_url=f"http://127.0.0.1:{server.server_address[1]}",
        models=["deepseek-flash"],
        default_model="deepseek-flash",
        api_key="sk-test",
        supports_thinking=True,
    )
    messages = [
        {"role": "user", "content": "生成一个网页"},
        {"role": "assistant", "content": None},
        {"role": "user", "content": "继续"},
    ]

    async def run():
        provider = DeepSeekProvider()
        try:
            events = []
            async for event in provider.stream(messages, [], conf, "deepseek-flash", "low"):
                events.append(event)
            return events
        finally:
            await provider.aclose()

    try:
        events = asyncio.run(run())
    finally:
        server.shutdown()
    assert any(event.get("type") == "message" for event in events)
    sent = _ThinkingHandler.requests[0]["messages"]
    assert not [item for item in sent if item.get("role") == "assistant"]
