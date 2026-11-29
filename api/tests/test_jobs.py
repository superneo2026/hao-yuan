from __future__ import annotations

import json
import re
import time


def _wait_status(client, session_id, statuses=("done", "error"), timeout=10.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        session = client.get(f"/api/sessions/{session_id}").json()["data"]["session"]
        last = session
        if session["status"] in statuses:
            return session
        time.sleep(0.1)
    raise AssertionError(f"session did not reach {statuses}: {last}")


def test_background_shell_job_notifies_and_is_readable(client, tmp_path):
    from core.harness import harness_instance
    from core.contracts import ToolContext
    from tools import dev

    harness = harness_instance()
    workspace = tmp_path / "bg"
    workspace.mkdir()
    session = client.post(
        "/api/sessions",
        json={"kind": "general", "title": "background job", "workspace": str(workspace)},
    ).json()["data"]
    try:
        ctx = ToolContext(runtime=harness.runtime, session=session, workspace=str(workspace))
        result = dev.run_shell(
            ctx,
            {"command": "echo haoyuan-background-ok", "background": True, "timeout": 30},
        )
        assert "[background] started job_" in result
        job_id = re.search(r"job_[0-9a-f]+", result).group(0)

        notes = []
        deadline = time.time() + 10
        while time.time() < deadline and not notes:
            notes = harness.jobs.drain(session["id"])
            if not notes:
                time.sleep(0.1)
        assert notes, "job completion notice was not queued"
        assert job_id in notes[0]
        assert "exit 0" in notes[0]

        listed = dev.job_tool(ctx, {"action": "list"})
        assert job_id in listed
        output = dev.job_tool(ctx, {"action": "output", "job_id": job_id})
        assert "haoyuan-background-ok" in output
    finally:
        client.delete(f"/api/sessions/{session['id']}/purge")


def test_background_job_notice_reaches_next_model_turn(client, tmp_path, monkeypatch):
    from core.harness import harness_instance

    harness = harness_instance()
    workspace = tmp_path / "notice"
    workspace.mkdir()
    session = client.post(
        "/api/sessions",
        json={"kind": "general", "title": "job notice", "workspace": str(workspace)},
    ).json()["data"]
    seen = {"found": False}

    async def fake_stream(provider, model, messages, tools=None, thinking="", strict=None):
        seen["found"] = any(
            message.get("role") == "user"
            and "[system job.finished]" in str(message.get("content") or "")
            for message in messages
        )
        yield {
            "type": "message",
            "message": {"role": "assistant", "content": "收到后台任务通知。", "tool_calls": []},
            "usage": {},
            "provider": "mock",
            "model": "mock",
            "fallbacks": [],
            "finish_reason": "stop",
        }

    monkeypatch.setattr(harness.gateway, "stream", fake_stream)
    harness.jobs.notes.setdefault(session["id"], []).append(
        "[system job.finished] job_test done (exit 0)"
    )
    try:
        client.post(
            f"/api/sessions/{session['id']}/messages",
            json={"content": "你好"},
        )
        final = _wait_status(client, session["id"], timeout=30)
        assert final["status"] == "done", final
        assert seen["found"] is True
    finally:
        client.delete(f"/api/sessions/{session['id']}/purge")


def test_background_subagent_notifies_parent(client, tmp_path, monkeypatch):
    import asyncio
    from core.harness import harness_instance

    harness = harness_instance()
    workspace = tmp_path / "subagent"
    workspace.mkdir()
    session = client.post(
        "/api/sessions",
        json={"kind": "general", "title": "background subagent", "workspace": str(workspace)},
    ).json()["data"]

    async def fake_run_subagent(session, args, state):
        await asyncio.sleep(0.05)
        return "SUBAGENT_OK"

    monkeypatch.setattr(harness.runtime, "_run_subagent", fake_run_subagent)
    loop = harness.jobs.loop
    assert loop is not None
    try:
        future = asyncio.run_coroutine_threadsafe(
            harness.runtime._start_background_subagent(
                session,
                {"description": "recon", "prompt": "look around", "background": True},
                {"strict_route": False},
            ),
            loop,
        )
        result = future.result(timeout=5)
        assert "started sa_" in result

        notes = []
        deadline = time.time() + 5
        while time.time() < deadline and not notes:
            notes = harness.jobs.drain(session["id"])
            if not notes:
                time.sleep(0.05)
        assert notes and "SUBAGENT_OK" in notes[0]

        refused = asyncio.run_coroutine_threadsafe(
            harness.runtime._start_background_subagent(
                session,
                {"description": "write", "prompt": "edit", "background": True, "readonly": False},
                {"strict_route": False},
            ),
            loop,
        ).result(timeout=5)
        assert "read-only" in refused
    finally:
        client.delete(f"/api/sessions/{session['id']}/purge")


def test_max_steps_with_deliverable_finishes_done(client, tmp_path, monkeypatch):
    from core.harness import harness_instance
    import core.runtime as runtime_module

    workspace = tmp_path / "maxsteps"
    workspace.mkdir()
    out = workspace / "plan.html"
    page = (
        "<!DOCTYPE html><html lang=\"zh-CN\"><head><title>Plan</title></head><body>"
        + "".join(f"<p>Section {index}: " + ("详细内容 " * 40) + "</p>" for index in range(1, 8))
        + "</body></html>"
    )

    async def fake_stream(provider, model, messages, tools=None, thinking="", strict=None):
        call = {
            "id": "call_write",
            "type": "function",
            "function": {
                "name": "write_file",
                "arguments": json.dumps({"path": str(out), "content": page}),
            },
        }
        yield {
            "type": "message",
            "message": {"role": "assistant", "content": "", "tool_calls": [call]},
            "usage": {},
            "provider": "mock",
            "model": "mock",
            "fallbacks": [],
            "finish_reason": "tool_calls",
        }

    monkeypatch.setattr(harness_instance().gateway, "stream", fake_stream)
    monkeypatch.setattr(runtime_module, "AGENT_MAX_STEPS", 1)
    monkeypatch.setattr(runtime_module, "AGENT_MAX_TOTAL_STEPS", 1)

    session = client.post(
        "/api/sessions",
        json={
            "kind": "dev",
            "title": "max steps partial",
            "workspace": str(workspace),
            "gate_mode": "allow_all",
        },
    ).json()["data"]
    try:
        client.post(
            f"/api/sessions/{session['id']}/messages",
            json={"content": f"write the plan to {out}"},
        )
        final = _wait_status(client, session["id"], timeout=30)
        assert final["status"] == "done", final
        assert out.is_file()
    finally:
        client.delete(f"/api/sessions/{session['id']}/purge")
