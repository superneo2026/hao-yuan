from __future__ import annotations

import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

from adapters.providers.deepseek import DeepSeekProvider
from configs.models import ProviderConfig

SSE_BODY = (
    'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1","function":{"name":"read_file","arguments":"{\\"path\\":"}}]},"finish_reason":null}]}\n\n'
    'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"\\"a.txt\\"}"}}]},"finish_reason":null}]}\n\n'
    'data: {"choices":[{"delta":{"tool_calls":[{"index":1,"id":"call_2","function":{"name":"read_file","arguments":"{\\"path\\":\\"b.txt\\"}"}}]},"finish_reason":null}]}\n\n'
    'data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}]}\n\n'
    'data: {"usage":{"prompt_tokens":10,"completion_tokens":5}}\n\n'
    'data: [DONE]\n\n'
).encode()


class _ToolStreamHandler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(SSE_BODY)))
        self.end_headers()
        self.wfile.write(SSE_BODY)

    def log_message(self, *args):
        pass


def test_adapter_emits_ready_tool_call_before_stream_end():
    server = HTTPServer(("127.0.0.1", 0), _ToolStreamHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    conf = ProviderConfig(
        name="stream-test",
        base_url=f"http://127.0.0.1:{server.server_address[1]}",
        models=["stream-model"],
        default_model="stream-model",
        api_key="sk-test",
        supports_tools=True,
    )

    async def run():
        provider = DeepSeekProvider()
        events = []
        try:
            async for event in provider.stream(
                [{"role": "user", "content": "read a and b"}], [], conf, "stream-model", ""
            ):
                events.append(event)
        finally:
            await provider.aclose()
        return events

    try:
        events = asyncio.run(run())
    finally:
        server.shutdown()

    ready = [event for event in events if event.get("type") == "tool_call_ready"]
    assert ready, events
    assert ready[0]["call"]["id"] == "call_1"
    assert ready[0]["call"]["arguments"] == {"path": "a.txt"}
    message = next(event for event in events if event.get("type") == "message")
    assert len(message["message"]["tool_calls"]) == 2


def test_adapter_parses_dsml_tool_markup_from_content():
    bar = "\uff5c\uff5cDSML\uff5c\uff5c"
    markup = (
        "I'll start by listing your Feishu wiki spaces.\n\n"
        f"<{bar} calls>\n"
        f'<{bar} invoke name="feishu.wiki.nodes">\n'
        f'<{bar} parameter name="space_id" string="true">sp1</{bar} parameter>\n'
        f'<{bar} parameter name="page_size" string="false">10</{bar} parameter>\n'
        f"</{bar} invoke>\n"
        f'<{bar} invoke name="feishu.wiki.list">\n\n</{bar} invoke>\n'
        f"</{bar} calls>"
    )
    chunks = [markup[:18], markup[18:60], markup[60:]]
    lines = []
    for part in chunks:
        lines.append(
            "data: "
            + json.dumps({"choices": [{"delta": {"content": part}, "finish_reason": None}]}, ensure_ascii=False)
        )
    lines.append('data: {"choices":[{"delta":{},"finish_reason":"stop"}]}')
    lines.append("data: [DONE]")
    body = ("\n\n".join(lines) + "\n\n").encode("utf-8")

    class _DsmlHandler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length") or 0)
            self.rfile.read(length)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), _DsmlHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    conf = ProviderConfig(
        name="dsml-test",
        base_url=f"http://127.0.0.1:{server.server_address[1]}",
        models=["deepseek-flash"],
        default_model="deepseek-flash",
        api_key="sk-test",
        supports_tools=True,
    )

    async def run():
        provider = DeepSeekProvider()
        events = []
        try:
            async for event in provider.stream(
                [{"role": "user", "content": "list wiki"}], [], conf, "deepseek-flash", ""
            ):
                events.append(event)
        finally:
            await provider.aclose()
        return events

    try:
        events = asyncio.run(run())
    finally:
        server.shutdown()

    deltas = "".join(event.get("text", "") for event in events if event.get("type") == "delta")
    assert "DSML" not in deltas
    message = next(event for event in events if event.get("type") == "message")
    assert message["message"]["content"] == "I'll start by listing your Feishu wiki spaces."
    calls = message["message"]["tool_calls"]
    assert [call["function"]["name"] for call in calls] == ["feishu.wiki.nodes", "feishu.wiki.list"]
    assert json.loads(calls[0]["function"]["arguments"]) == {"space_id": "sp1", "page_size": 10}
    assert json.loads(calls[1]["function"]["arguments"]) == {}


def test_context_keeps_reasoning_content_for_assistant_tool_calls():
    from core.context import _row_to_message

    calls = [{"id": "call_1", "type": "function", "function": {"name": "feishu.wiki.list", "arguments": "{}"}}]
    message = _row_to_message(
        {
            "role": "assistant",
            "content": "",
            "reasoning": "I should list Feishu wiki spaces first.",
            "tool_args": json.dumps(calls),
        }
    )
    assert message["reasoning_content"] == "I should list Feishu wiki spaces first."
    assert message["tool_calls"] == calls


def _wait_status(client, session_id, statuses=("done", "error"), timeout=15.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        session = client.get(f"/api/sessions/{session_id}").json()["data"]["session"]
        last = session
        if session["status"] in statuses:
            return session
        time.sleep(0.1)
    raise AssertionError(f"session did not reach {statuses}: {last}")


def test_runtime_executes_early_read_only_tool_once(client, tmp_path, monkeypatch):
    from core.harness import harness_instance

    workspace = tmp_path / "early_ws"
    workspace.mkdir()
    (workspace / "a.txt").write_text("A\n", encoding="utf-8")
    (workspace / "b.txt").write_text("B\n", encoding="utf-8")
    state = {"calls": 0}

    def call(call_id: str, path: str) -> dict:
        return {
            "id": call_id,
            "type": "function",
            "function": {"name": "read_file", "arguments": json.dumps({"path": path})},
        }

    async def fake_stream(provider, model, messages, tools=None, thinking="", strict=None):
        state["calls"] += 1
        if state["calls"] == 1:
            yield {
                "type": "tool_call_ready",
                "call": {"id": "call_1", "name": "read_file", "arguments": {"path": "a.txt"}},
            }
            await asyncio.sleep(0.15)
            yield {
                "type": "message",
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [call("call_1", "a.txt"), call("call_2", "b.txt")],
                },
                "usage": {},
                "provider": "mock",
                "model": "mock",
                "fallbacks": [],
                "finish_reason": "tool_calls",
            }
        else:
            yield {
                "type": "message",
                "message": {"role": "assistant", "content": "done", "tool_calls": []},
                "usage": {},
                "provider": "mock",
                "model": "mock",
                "fallbacks": [],
                "finish_reason": "stop",
            }

    monkeypatch.setattr(harness_instance().gateway, "stream", fake_stream)
    session = client.post(
        "/api/sessions",
        json={
            "kind": "dev",
            "title": "early tools",
            "workspace": str(workspace),
            "gate_mode": "allow_all",
        },
    ).json()["data"]
    try:
        client.post(
            f"/api/sessions/{session['id']}/messages",
            json={"content": "read a.txt and b.txt then summarize"},
        )
        final = _wait_status(client, session["id"])
        assert final["status"] == "done", final
        events = client.get(f"/api/sessions/{session['id']}/events?limit=5000").json()["data"]

        def payload_of(item):
            payload = item["payload"]
            return json.loads(payload) if isinstance(payload, str) else payload

        starts = [
            (index, payload_of(item))
            for index, item in enumerate(events)
            if item["type"] == "tool.start"
        ]
        call_1_starts = [payload for _, payload in starts if payload.get("call_id") == "call_1"]
        assert len(call_1_starts) == 1, starts
        first_start = next(index for index, payload in starts if payload.get("call_id") == "call_1")
        assistant_saved = next(
            index
            for index, item in enumerate(events)
            if item["type"] == "message.saved"
            and payload_of(item).get("role") == "assistant"
        )
        assert first_start < assistant_saved
    finally:
        client.delete(f"/api/sessions/{session['id']}/purge")
