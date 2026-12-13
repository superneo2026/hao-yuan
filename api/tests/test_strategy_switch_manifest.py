from __future__ import annotations

import json
import time


def _wait_status(client, session_id, statuses=("done", "error"), timeout=45.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        session = client.get(f"/api/sessions/{session_id}").json()["data"]["session"]
        last = session
        if session["status"] in statuses:
            return session
        time.sleep(0.1)
    raise AssertionError(f"session did not reach {statuses}: {last}")


def test_install_loop_triggers_strategy_switch_and_manifest(client, tmp_path, monkeypatch):
    """A run stuck re-installing deps against the system interpreter must first
    switch strategy (venv/mirror) instead of stopping immediately, and the final
    stop must ship a machine-readable manifest with the install-loop evidence."""
    from core.harness import harness_instance

    workspace = tmp_path / "rt"
    workspace.mkdir()

    counter = {"n": 0}

    async def fake_stream(provider, model, messages, tools=None, thinking="", strict=None):
        counter["n"] += 1
        call = {
            "id": f"call_{counter['n']}",
            "type": "function",
            "function": {
                # An install-loop signature that is cheap to execute in tests.
                "name": "run_shell",
                "arguments": json.dumps({"command": "echo pip install edge-tts"}),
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

    session = client.post(
        "/api/sessions",
        json={"kind": "dev", "title": "install loop", "workspace": str(workspace), "gate_mode": "allow_all"},
    ).json()["data"]
    client.post(
        f"/api/sessions/{session['id']}/messages",
        json={"content": "build the realtime voice chat app"},
    )

    final = _wait_status(client, session["id"])
    assert final["status"] == "error"
    assert "no progress" in (final["error"] or "")

    events = client.get(f"/api/sessions/{session['id']}/events?limit=8000").json()["data"]
    types = [item["type"] for item in events]
    assert "no_progress.strategy_switch" in types, types[-30:]
    assert "task.manifest" in types, types[-30:]

    manifests = list((workspace / ".haoyuan").glob("manifest-*.json"))
    assert manifests, "manifest must be written on a loop stop"
    data = json.loads(manifests[0].read_text(encoding="utf-8"))
    assert data["schema"] == "haoyuan.manifest/v1"
    assert data["status"] == "error"
    assert data["install_loop"] is True
    assert any("pip install" in call for call in data["recent_shell_calls"])
    assert data["next_steps"]


COMPLETE_PAGE = (
    "<!DOCTYPE html><html lang=\"zh-CN\"><head><title>Site</title></head><body>"
    + "".join(f"<p>Section {i}: " + ("详细内容 " * 30) + "</p>" for i in range(1, 16))
    + "</body></html>"
)


def test_clean_done_emits_manifest_with_access_link(client, tmp_path, monkeypatch):
    """A clean completion that started a server must ship the access link and a
    manifest (HY-15: never 'done' without the URL; HY-10: always a manifest)."""
    from core.harness import harness_instance

    workspace = tmp_path / "site"
    workspace.mkdir()
    out = workspace / "index.html"

    counter = {"n": 0}

    async def fake_stream(provider, model, messages, tools=None, thinking="", strict=None):
        counter["n"] += 1
        step = counter["n"]
        if step == 1:
            call = {
                "id": "c_write",
                "type": "function",
                "function": {"name": "write_file", "arguments": json.dumps({"path": str(out), "content": COMPLETE_PAGE})},
            }
            message = {"role": "assistant", "content": "", "tool_calls": [call]}
        elif step == 2:
            call = {
                "id": "c_serve",
                "type": "function",
                "function": {"name": "run_shell", "arguments": json.dumps({"command": "echo python -m http.server 8099"})},
            }
            message = {"role": "assistant", "content": "", "tool_calls": [call]}
        else:
            message = {"role": "assistant", "content": "站点已生成并启动预览。", "tool_calls": []}
        yield {
            "type": "message",
            "message": message,
            "usage": {},
            "provider": "mock",
            "model": "mock",
            "fallbacks": [],
            "finish_reason": "stop" if not message.get("tool_calls") else "tool_calls",
        }

    monkeypatch.setattr(harness_instance().gateway, "stream", fake_stream)

    session = client.post(
        "/api/sessions",
        json={"kind": "dev", "title": "clean done link", "workspace": str(workspace), "gate_mode": "allow_all"},
    ).json()["data"]
    client.post(f"/api/sessions/{session['id']}/messages", json={"content": f"build the site and write it to {out}"})

    final = _wait_status(client, session["id"])
    assert final["status"] == "done"
    assert out.is_file()

    events = client.get(f"/api/sessions/{session['id']}/events?limit=8000").json()["data"]
    assert "task.manifest" in [item["type"] for item in events]

    manifests = list((workspace / ".haoyuan").glob("manifest-*.json"))
    assert manifests
    data = json.loads(manifests[0].read_text(encoding="utf-8"))
    assert data["status"] == "done"
    assert "http://127.0.0.1:8099/" in data["access"]["served_urls"]

    done_events = [item for item in events if item["type"] == "done"]
    assert done_events
    assert "访问链接" in (done_events[-1]["payload"].get("text") or "")
    assert "http://127.0.0.1:8099/" in (done_events[-1]["payload"].get("text") or "")

