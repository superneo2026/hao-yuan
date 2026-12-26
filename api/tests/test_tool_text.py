from __future__ import annotations

import json
import time

from core.harness import harness_instance
from core.tool_text import extract_text_tool_calls


def test_extracts_text_tool_call_and_removes_raw_json():
    text = (
        "\n\n[Tool call: make_plan]\n"
        '{"title": "计划", "sections": [{"title": "a", "html": "<p>x</p>"}]}'
    )
    cleaned, calls, errors = extract_text_tool_calls(text)
    assert cleaned == ""
    assert errors == []
    assert len(calls) == 1
    assert calls[0]["function"]["name"] == "make_plan"
    args = json.loads(calls[0]["function"]["arguments"])
    assert args["title"] == "计划"
    assert args["sections"][0]["html"] == "<p>x</p>"


def test_keeps_surrounding_text_and_multiple_blocks():
    text = '前言\n[Tool call: a]\n{"x": 1}\n中间\n[Tool call: b]\n{"y": 2}\n后记'
    cleaned, calls, errors = extract_text_tool_calls(text)
    assert cleaned == "前言\n\n中间\n\n后记"
    assert [c["function"]["name"] for c in calls] == ["a", "b"]
    assert errors == []


def test_malformed_json_is_hidden_not_rendered():
    text = '[Tool call: make_plan]\n{"title": "broken"'
    cleaned, calls, errors = extract_text_tool_calls(text)
    assert calls == []
    assert errors == ["make_plan"]
    assert "broken" not in cleaned
    assert "[Tool call" not in cleaned


def test_plain_prose_mentioning_marker_is_untouched():
    text = "普通回答 [Tool call: something] 没有 JSON"
    cleaned, calls, errors = extract_text_tool_calls(text)
    assert cleaned == text
    assert calls == [] and errors == []


def _assistant(calls=None, content=""):
    return {
        "type": "message",
        "message": {"role": "assistant", "content": content, "tool_calls": list(calls or [])},
        "usage": {},
        "provider": "mock",
        "model": "mock",
        "fallbacks": [],
        "finish_reason": "tool_calls" if calls else "stop",
    }


def _wait(client, session_id, timeout=20.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = client.get(f"/api/sessions/{session_id}").json()["data"]["session"]
        if last["status"] in ("done", "error"):
            return last
        time.sleep(0.1)
    raise AssertionError(f"session did not finish: {last}")


def test_plan_textual_tool_call_executes_and_chat_stays_clean(client, tmp_path, monkeypatch):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    plan_json = {
        "title": "十二个月改变世界计划",
        "summary": "先验证问题，再做 v1。",
        "kpis": [{"name": "用户", "value": "1000"}],
        "sections": [
            {"title": "背景", "html": "<p>背景说明</p>"},
            {"title": "路线图", "html": "<p>路线图说明</p>"},
        ],
    }
    seen_tools: list[set[str]] = []
    calls = {"n": 0}

    async def fake_stream(provider, model, messages, tools=None, thinking="", strict=None):
        seen_tools.append({(item.get("function") or {}).get("name") for item in (tools or [])})
        calls["n"] += 1
        if calls["n"] == 1:
            # Simulate the observed model behaviour: a textual pseudo tool call
            # instead of a structured tool_calls entry.
            yield _assistant([], content="\n\n[Tool call: make_plan]\n" + json.dumps(plan_json, ensure_ascii=False))
        else:
            yield _assistant([], content="计划文档已生成，可以打开查看。")

    monkeypatch.setattr(harness_instance().gateway, "stream", fake_stream)
    session = client.post(
        "/api/sessions",
        json={
            "kind": "auto",
            "title": "plan text call",
            "workspace": str(workspace),
            "provider": "mock",
            "model": "mock-deterministic",
            "gate_mode": "allow_all",
        },
    ).json()["data"]
    bound = client.post("/api/roles/session-agent", json={"session_id": session["id"], "agent": "coding"})
    assert bound.status_code == 200, bound.text
    client.post(f"/api/sessions/{session['id']}/messages", json={"content": "输出你的详细计划"})
    final = _wait(client, session["id"])
    assert final["status"] == "done", final.get("error")

    # The pinned coding agent must expose make_plan for plan requests.
    assert seen_tools and "make_plan" in seen_tools[0], seen_tools[:1]

    events = client.get(f"/api/sessions/{session['id']}/events", params={"limit": 500}).json()["data"]
    tool_starts = [e["payload"].get("tool") for e in events if e["type"] == "tool.start"]
    assert "make_plan" in tool_starts
    assert not any(e["type"] == "write.nudge" for e in events)
    artifact = next((e["payload"] for e in events if e["type"] == "artifact.created"), {})
    assert artifact.get("path") and str(artifact["path"]).endswith(".html")
    done = next((e["payload"] for e in events if e["type"] == "done"), {})
    assert str(done.get("summary") or "").startswith("plan created:")
    completion = done.get("completion") or {}
    assert completion.get("status") == "done"

    messages = client.get(f"/api/sessions/{session['id']}/messages").json()["data"]
    assistant_texts = [str(m.get("content") or "") for m in messages if m.get("role") == "assistant"]
    assert any("计划文档已生成" in text for text in assistant_texts)
    for text in assistant_texts:
        assert "[Tool call" not in text
        assert '"sections"' not in text
    # No unrequested workspace files were created by the plan task.
    assert [p.name for p in workspace.iterdir() if p.name != ".haoyuan"] == []
