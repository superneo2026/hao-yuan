from __future__ import annotations

import json
import time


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


def test_runtime_snapshot_and_revert_created_file(client, tmp_path, monkeypatch):
    from core.harness import harness_instance

    workspace = tmp_path / "snap_ws"
    workspace.mkdir()
    out = workspace / "out.txt"
    payload = "hello snapshot\n" * 20

    async def fake_stream(provider, model, messages, tools=None, thinking="", strict=None):
        call = {
            "id": "call_write",
            "type": "function",
            "function": {
                "name": "write_file",
                "arguments": json.dumps({"path": str(out), "content": payload}),
            },
        }
        yield {
            "type": "message",
            "message": {"role": "assistant", "content": "written", "tool_calls": [call]},
            "usage": {},
            "provider": "mock",
            "model": "mock",
            "fallbacks": [],
            "finish_reason": "tool_calls",
        }

    monkeypatch.setattr(harness_instance().gateway, "stream", fake_stream)
    session = client.post(
        "/api/sessions",
        json={
            "kind": "dev",
            "title": "snapshot created",
            "workspace": str(workspace),
            "gate_mode": "allow_all",
        },
    ).json()["data"]
    try:
        client.post(
            f"/api/sessions/{session['id']}/messages",
            json={"content": f"write the text to {out}"},
        )
        final = _wait_status(client, session["id"])
        assert final["status"] == "done", final
        assert out.is_file()

        listed = client.get(f"/api/sessions/{session['id']}/snapshots").json()["data"]
        rows = listed["snapshots"]
        assert rows and any(row["path"].endswith("out.txt") for row in rows)

        reverted = client.post(f"/api/sessions/{session['id']}/revert", json={}).json()
        assert reverted["code"] == 200, reverted
        assert not out.exists()
    finally:
        client.delete(f"/api/sessions/{session['id']}/purge")


def test_runtime_snapshot_restores_previous_content(client, tmp_path, monkeypatch):
    from core.harness import harness_instance

    workspace = tmp_path / "snap_ws2"
    workspace.mkdir()
    out = workspace / "note.txt"
    out.write_text("ORIGINAL\n" * 20, encoding="utf-8")

    async def fake_stream(provider, model, messages, tools=None, thinking="", strict=None):
        call = {
            "id": "call_write",
            "type": "function",
            "function": {
                "name": "write_file",
                "arguments": json.dumps({"path": str(out), "content": "REPLACED\n" * 20}),
            },
        }
        yield {
            "type": "message",
            "message": {"role": "assistant", "content": "written", "tool_calls": [call]},
            "usage": {},
            "provider": "mock",
            "model": "mock",
            "fallbacks": [],
            "finish_reason": "tool_calls",
        }

    monkeypatch.setattr(harness_instance().gateway, "stream", fake_stream)
    session = client.post(
        "/api/sessions",
        json={
            "kind": "dev",
            "title": "snapshot restore",
            "workspace": str(workspace),
            "gate_mode": "allow_all",
        },
    ).json()["data"]
    try:
        client.post(
            f"/api/sessions/{session['id']}/messages",
            json={"content": f"overwrite the text in {out}"},
        )
        final = _wait_status(client, session["id"])
        assert final["status"] == "done", final
        assert "REPLACED" in out.read_text(encoding="utf-8")

        reverted = client.post(f"/api/sessions/{session['id']}/revert", json={}).json()
        assert reverted["code"] == 200, reverted
        assert "ORIGINAL" in out.read_text(encoding="utf-8")
    finally:
        client.delete(f"/api/sessions/{session['id']}/purge")
