from __future__ import annotations

import json
import time

import pytest

from core.harness import harness_instance

CASE_PROMPT = "帮我调研一下AI团队的技术，当前主流使用什么方法实现AI团队技术"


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


def _call(call_id, name, args):
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


def _wait(client, session_id, timeout=20.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = client.get(f"/api/sessions/{session_id}").json()["data"]["session"]
        if last["status"] in ("done", "error"):
            return last
        time.sleep(0.1)
    raise AssertionError(f"session did not finish: {last}")


def test_research_brief_blocks_writes_and_finishes_with_certificate(client, tmp_path, monkeypatch):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    seen_tools: list[set[str]] = []
    calls = {"n": 0}

    async def fake_stream(provider, model, messages, tools=None, thinking="", strict=None):
        seen_tools.append({(item.get("function") or {}).get("name") for item in (tools or [])})
        calls["n"] += 1
        if calls["n"] == 1:
            yield _assistant([_call("w1", "write_file", {"path": "unrequested.html", "content": "<html></html>"})])
        elif calls["n"] == 2:
            yield _assistant([_call("s1", "run_shell", {"command": "echo hi > leaked.txt"})])
        else:
            yield _assistant([], content="结论：主流是多智能体分层编排（主管-子代理/交接/图工作流）。来源：https://example.com")

    monkeypatch.setattr(harness_instance().gateway, "stream", fake_stream)
    session = client.post(
        "/api/sessions",
        json={
            "kind": "auto",
            "title": "research brief guard",
            "workspace": str(workspace),
            "provider": "mock",
            "model": "mock-deterministic",
            "gate_mode": "allow_all",
        },
    ).json()["data"]
    after = client.get(f"/api/sessions/{session['id']}/events", params={"limit": 10}).json()["data"][-1]["id"] if False else 0
    client.post(f"/api/sessions/{session['id']}/messages", json={"content": CASE_PROMPT})
    final = _wait(client, session["id"])
    if final["status"] != "done":
        dbg_events = client.get(f"/api/sessions/{session['id']}/events", params={"limit": 200}).json()["data"]
        raise AssertionError((final.get("error"), [e["type"] for e in dbg_events[-15:]], dbg_events[-5:]))

    # No unrequested artifact or shell side effects were created.
    assert not (workspace / "unrequested.html").exists()
    assert not (workspace / "leaked.txt").exists()
    assert not (workspace / "deploy-info.json").exists()

    # The prepared tool schema for a quick research task never exposes write/shell.
    assert seen_tools, "model was never called"
    for names in seen_tools:
        assert "write_file" not in names
        assert "run_shell" not in names
        assert "web_fetch" in names

    events = client.get(f"/api/sessions/{session['id']}/events", params={"limit": 500}).json()["data"]
    route = next(item for item in events if item["type"] == "route")
    assert route["payload"]["tier"] == "T1"
    assert route["payload"]["intent"] == "research_brief"
    contract_event = next(item for item in events if item["type"] == "task.contract")
    assert contract_event["payload"]["write_required"] is False
    done = next(item for item in events if item["type"] == "done")
    completion = done["payload"].get("completion") or {}
    checks = {item["name"]: item["ok"] for item in completion.get("checks") or []}
    assert checks.get("no_workspace_writes") is True
    assert checks.get("no_shell_calls") is True
    assert completion.get("status") == "done"


def test_build_completion_flags_deploy_contract_issue(tmp_path):
    runtime = harness_instance().runtime
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "deploy-info.json").write_text(
        json.dumps(
            {
                "url": "http://127.0.0.1:8099/",
                "host": "127.0.0.1",
                "port": 8099,
                "pid": 12345,
                "start_command": "python -m http.server 8099",
            }
        ),
        encoding="utf-8",
    )
    state = {
        "contract": {
            "tier": "T3",
            "intent": "artifact_build",
            "allow_write": True,
            "allow_deploy": True,
            "acceptance": ["deliverable_written", "deploy_contract"],
            "assumptions": [],
        },
        "shell_calls": ["python -m http.server 8099"],
        "written_paths": [str(workspace / "deploy-info.json")],
        "output_targets": [str(workspace)],
    }
    issues = runtime._deploy_contract_issues({"id": "s1", "workspace": str(workspace)}, state)
    assert any("8099" in issue for issue in issues)
    completion = runtime._build_completion({"id": "s1", "workspace": str(workspace)}, state, "done")
    deploy_check = next(item for item in completion["checks"] if item["name"] == "deploy_contract")
    assert deploy_check["ok"] is False
    assert completion["status"] == "incomplete"


def test_build_completion_accepts_valid_deploy_info(tmp_path):
    runtime = harness_instance().runtime
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "deploy-info.json").write_text(
        json.dumps(
            {
                "url": "http://127.0.0.1:24080/",
                "host": "127.0.0.1",
                "port": 24080,
                "pid": 12345,
                "start_command": "python -m http.server 24080",
            }
        ),
        encoding="utf-8",
    )
    state = {
        "contract": {
            "tier": "T3",
            "intent": "artifact_build",
            "allow_write": True,
            "allow_deploy": True,
            "acceptance": ["deliverable_written", "deploy_contract"],
            "assumptions": [],
        },
        "shell_calls": ["python -m http.server 24080"],
        "written_paths": [str(workspace / "deploy-info.json")],
        "output_targets": [str(workspace)],
    }
    issues = runtime._deploy_contract_issues({"id": "s1", "workspace": str(workspace)}, state)
    assert issues == []
    completion = runtime._build_completion({"id": "s1", "workspace": str(workspace)}, state, "done")
    assert completion["status"] == "done"
