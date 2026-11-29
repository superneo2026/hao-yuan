from __future__ import annotations

import json
import time

from core.diagnostics import collect


def test_collect_flags_python_syntax_error(tmp_path):
    broken = tmp_path / "broken.py"
    broken.write_text("def broken(:\n    pass\n", encoding="utf-8")
    report = collect(str(tmp_path), [str(broken)])
    assert "broken.py" in report
    assert "invalid syntax" in report.lower() or "syntax" in report.lower()


def test_collect_skips_scratch_files(tmp_path):
    scratch = tmp_path / ".tmp_broken.py"
    scratch.write_text("def broken(:\n", encoding="utf-8")
    assert collect(str(tmp_path), [str(scratch)]) == ""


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


def test_runtime_injects_diagnostics_after_broken_edit(client, tmp_path, monkeypatch):
    from core.harness import harness_instance

    workspace = tmp_path / "diag_ws"
    workspace.mkdir()
    out = workspace / "broken.py"
    state = {"calls": 0}

    async def fake_stream(provider, model, messages, tools=None, thinking="", strict=None):
        state["calls"] += 1
        if state["calls"] == 1:
            call = {
                "id": "call_write",
                "type": "function",
                "function": {
                    "name": "write_file",
                    "arguments": json.dumps({"path": str(out), "content": "def broken(:\n    pass\n"}),
                },
            }
            message = {"role": "assistant", "content": "", "tool_calls": [call]}
            finish = "tool_calls"
        else:
            message = {"role": "assistant", "content": "done", "tool_calls": []}
            finish = "stop"
        yield {
            "type": "message",
            "message": message,
            "usage": {},
            "provider": "mock",
            "model": "mock",
            "fallbacks": [],
            "finish_reason": finish,
        }

    monkeypatch.setattr(harness_instance().gateway, "stream", fake_stream)
    session = client.post(
        "/api/sessions",
        json={
            "kind": "dev",
            "title": "diagnostics",
            "workspace": str(workspace),
            "gate_mode": "allow_all",
        },
    ).json()["data"]
    try:
        client.post(
            f"/api/sessions/{session['id']}/messages",
            json={"content": f"write a python script to {out}"},
        )
        final = _wait_status(client, session["id"])
        assert final["status"] == "done", final
        events = client.get(f"/api/sessions/{session['id']}/events?limit=5000").json()["data"]
        assert any(item["type"] == "diagnostics.result" for item in events)
    finally:
        client.delete(f"/api/sessions/{session['id']}/purge")
