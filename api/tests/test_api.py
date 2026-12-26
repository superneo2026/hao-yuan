from __future__ import annotations

import json
import time

from configs.models import resolve


def wait_status(client, session_id, statuses=("done", "error"), timeout=8.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        response = client.get(f"/api/sessions/{session_id}")
        assert response.status_code == 200
        session = response.json()["data"]["session"]
        last = session
        if session["status"] in statuses:
            return session
        time.sleep(0.08)
    raise AssertionError(f"session did not reach {statuses}: {last}")


def test_health_and_plugins(client):
    health = client.get("/api/health").json()["data"]
    assert health["status"] == "ok"
    assert health["tools"] >= 24
    names = {plugin["name"]: plugin for plugin in health["plugins"]}
    assert {"coding", "plans", "orchestrator"} <= set(names)
    # The AI supervisor is a built-in capability, not an installable plugin.
    assert "supervisor" not in names
    assert client.get("/api/supervisor/overview").status_code == 200
    assert names["coding"]["loaded"] is True
    if "embodied" in names:
        assert names["embodied"]["enabled"] is False
    assert client.get("/api/models").json()["data"]["providers"]
    assert client.get("/api/skills").json()["data"]
    assert client.get("/api/approvals").json()["data"] == []


def test_general_chat_mock(client):
    session = client.post("/api/sessions", json={"kind": "general", "title": "smoke"}).json()["data"]
    response = client.post(f"/api/sessions/{session['id']}/messages", json={"content": "hello"})
    assert response.status_code == 200
    final = wait_status(client, session["id"])
    assert final["status"] == "done"
    messages = client.get(f"/api/sessions/{session['id']}/messages").json()["data"]
    assert messages[0]["role"] == "user"
    assert any(message["role"] == "assistant" for message in messages)
    events = client.get(f"/api/sessions/{session['id']}/events").json()["data"]
    types = {event["type"] for event in events}
    assert "session.status" in types and "done" in types and "message.saved" in types
    detail = client.get(f"/api/sessions/{session['id']}").json()["data"]["session"]
    assert detail["last_event_id"] > 0
    stream = client.get(f"/api/sessions/{session['id']}/stream", params={"after_id": 0})
    assert stream.status_code == 200
    assert '"type": "stream.end"' in stream.text
    assert '"type": "delta"' in stream.text or '"type": "message.saved"' in stream.text


def test_stream_run_id_replays_only_selected_run(client):
    session = client.post("/api/sessions", json={"kind": "general", "title": "run replay"}).json()["data"]
    sid = session["id"]
    client.post(f"/api/sessions/{sid}/messages", json={"content": "hello"})
    wait_status(client, sid)
    client.post(f"/api/sessions/{sid}/messages", json={"content": "hello again"})
    run_ids: set[str] = set()
    deadline = time.time() + 8.0
    while time.time() < deadline:
        events = client.get(f"/api/sessions/{sid}/events").json()["data"]
        run_ids = {e.get("run_id") for e in events if e.get("run_id")}
        current = client.get(f"/api/sessions/{sid}").json()["data"]["session"]
        if len(run_ids) >= 2 and current["status"] in ("done", "error"):
            break
        time.sleep(0.08)
    assert len(run_ids) >= 2
    target = sorted(run_ids)[-1]
    stream = client.get(f"/api/sessions/{sid}/stream", params={"after_id": 0, "run_id": target})
    assert stream.status_code == 200
    assert '"type": "stream.end"' in stream.text
    seen = 0
    for line in stream.text.splitlines():
        if not line.startswith("data: "):
            continue
        payload = json.loads(line[6:])
        if payload.get("type") == "stream.end":
            continue
        assert payload.get("run_id") == target, payload
        seen += 1
    assert seen > 0


def test_stream_msg_id_matches_persisted_message(client):
    session = client.post("/api/sessions", json={"kind": "general", "title": "stream ids"}).json()["data"]
    client.post(f"/api/sessions/{session['id']}/messages", json={"content": "hello"})
    final = wait_status(client, session["id"])
    assert final["status"] == "done", final.get("error")
    events = client.get(f"/api/sessions/{session['id']}/events").json()["data"]
    saved = [e for e in events if e["type"] == "message.saved" and e["payload"].get("role") == "assistant"]
    deltas = [e for e in events if e["type"] == "delta"]
    assert saved and deltas
    saved_ids = {e["payload"]["msg_id"] for e in saved}
    # Streaming tokens must carry the persisted message id, otherwise the UI cannot tell that the
    # live bubble and the saved bubble are the same reply (it briefly renders the answer twice).
    assert {e["payload"]["msg_id"] for e in deltas} <= saved_ids
    messages = client.get(f"/api/sessions/{session['id']}/messages").json()["data"]
    assert saved_ids <= {message["id"] for message in messages}


def test_first_message_auto_titles_session(client):
    session = client.post("/api/sessions", json={"kind": "general", "title": ""}).json()["data"]
    assert session["title"] == "New conversation"
    client.post(
        f"/api/sessions/{session['id']}/messages",
        json={"content": "帮我修复登录 bug", "locale": "zh-CN"},
    )
    final = wait_status(client, session["id"])
    assert final["status"] == "done"
    title = final["title"]
    for _ in range(30):
        if title not in ("New conversation", ""):
            break
        time.sleep(0.1)
        title = client.get(f"/api/sessions/{session['id']}").json()["data"]["session"]["title"]
    assert "修复登录" in title, title


def test_greeting_does_not_start_workspace_task(client, tmp_path):
    workspace = tmp_path / "greet"
    workspace.mkdir()
    session = client.post(
        "/api/sessions",
        json={"kind": "coding", "title": "greeting", "workspace": str(workspace)},
    ).json()["data"]
    client.post(f"/api/sessions/{session['id']}/messages", json={"content": "你好吗"})
    final = wait_status(client, session["id"])
    assert final["status"] == "done", final.get("error")
    events = client.get(f"/api/sessions/{session['id']}/events").json()["data"]
    types = [event["type"] for event in events]
    assert "write.nudge" not in types
    assert "tool.start" not in types
    route = next(event for event in events if event["type"] == "route")
    assert route["payload"]["qa"] is True
    assert route["payload"]["casual"] is True
    assert route["payload"]["agent"] == "general"


def test_casual_chat_uses_general_agent(client, tmp_path):
    workspace = tmp_path / "casual"
    workspace.mkdir()
    session = client.post(
        "/api/sessions",
        json={"kind": "coding", "title": "casual", "workspace": str(workspace)},
    ).json()["data"]
    client.post(f"/api/sessions/{session['id']}/messages", json={"content": "今天天气不错"})
    final = wait_status(client, session["id"])
    assert final["status"] == "done", final.get("error")
    events = client.get(f"/api/sessions/{session['id']}/events").json()["data"]
    types = [event["type"] for event in events]
    assert "write.nudge" not in types
    assert "tool.start" not in types
    route = next(event for event in events if event["type"] == "route")
    assert route["payload"]["agent"] == "general"
    assert route["payload"]["casual"] is True


def test_personal_planning_question_does_not_inspect_workspace(client, tmp_path):
    workspace = tmp_path / "advice"
    workspace.mkdir()
    (workspace / "private-note.txt").write_text("do not scan", encoding="utf-8")
    session = client.post(
        "/api/sessions",
        json={"kind": "auto", "title": "advice", "workspace": str(workspace)},
    ).json()["data"]
    bound = client.post(
        "/api/roles/session-agent",
        json={"session_id": session["id"], "agent": "coding"},
    )
    assert bound.status_code == 200
    client.post(
        f"/api/sessions/{session['id']}/messages",
        json={"content": "我是一个程序员，我要在2027年，实现个人财务自由"},
    )
    final = wait_status(client, session["id"])
    assert final["status"] == "done", final.get("error")
    events = client.get(f"/api/sessions/{session['id']}/events").json()["data"]
    types = [event["type"] for event in events]
    assert "tool.start" not in types
    assert "write.nudge" not in types
    route = next(event for event in events if event["type"] == "route")
    assert route["payload"]["casual"] is True
    assert route["payload"]["inspect"] is False
    assert route["payload"]["agent"] == "general"
    messages = client.get(f"/api/sessions/{session['id']}/messages").json()["data"]
    assert not any(message.get("kind") == "delivery_summary" for message in messages)


def test_non_first_question_html_output_saves_real_html_page(client, tmp_path):
    workspace = tmp_path / "htmlout"
    workspace.mkdir()
    session = client.post(
        "/api/sessions",
        json={"kind": "auto", "title": "html follow-up", "workspace": str(workspace)},
    ).json()["data"]
    client.post(f"/api/sessions/{session['id']}/messages", json={"content": "什么是依赖注入"})
    first = wait_status(client, session["id"])
    assert first["status"] == "done", first.get("error")
    client.post(
        f"/api/sessions/{session['id']}/messages",
        json={"content": "总结一下上面的内容", "output": {"mode": "html"}},
    )
    deadline = time.time() + 8.0
    saved = None
    while time.time() < deadline:
        events = client.get(f"/api/sessions/{session['id']}/events").json()["data"]
        found = next((event for event in reversed(events) if event["type"] == "output.saved"), None)
        if found:
            saved = found["payload"]
            break
        time.sleep(0.08)
    assert saved, "output.saved event was not emitted"
    final = wait_status(client, session["id"])
    assert final["status"] == "done", final.get("error")
    assert saved["mode"] == "html"
    assert saved["ok"] is True
    assert saved["html_page_id"]
    page = client.get(f"/api/knowledge/html-pages/{saved['html_page_id']}/view")
    assert page.status_code == 200
    html_text = page.text
    assert html_text.startswith("<!DOCTYPE html>")
    assert "<html" in html_text and "<body" in html_text and "</html>" in html_text
    assert "<main class=\"page\">" in html_text
    assert "AI 输出" not in html_text


def test_vague_message_does_not_force_write(client, tmp_path):
    workspace = tmp_path / "vague"
    workspace.mkdir()
    session = client.post(
        "/api/sessions",
        json={"kind": "coding", "title": "vague", "workspace": str(workspace)},
    ).json()["data"]
    client.post(f"/api/sessions/{session['id']}/messages", json={"content": "???"})
    final = wait_status(client, session["id"])
    assert final["status"] == "done", final.get("error")
    events = client.get(f"/api/sessions/{session['id']}/events").json()["data"]
    types = [event["type"] for event in events]
    assert "write.nudge" not in types
    assert "tool.start" not in types
    route = next(event for event in events if event["type"] == "route")
    assert route["payload"]["agent"] == "general"


def test_server_inspection_question_does_not_force_write(client, tmp_path):
    workspace = tmp_path / "inspect"
    workspace.mkdir()
    session = client.post(
        "/api/sessions",
        json={"kind": "coding", "title": "inspect server", "workspace": str(workspace)},
    ).json()["data"]
    client.post(f"/api/sessions/{session['id']}/messages", json={"content": "当前服务器有什么站点"})
    final = wait_status(client, session["id"])
    assert final["status"] == "done", final.get("error")
    events = client.get(f"/api/sessions/{session['id']}/events").json()["data"]
    types = [event["type"] for event in events]
    assert "write.nudge" not in types
    route = next(event for event in events if event["type"] == "route")
    assert route["payload"]["inspect"] is True
    assert route["payload"]["agent"] != "general"


def test_coding_write_with_auto_gate(client, tmp_path):
    workspace = tmp_path / "repo"
    workspace.mkdir()
    response = client.post(
        "/api/sessions",
        json={
            "kind": "dev",
            "title": "write file",
            "workspace": str(workspace),
            "gate_mode": "allow_all",
        },
    )
    session = response.json()["data"]
    assert session["workspace"] == str(workspace)
    client.post(f"/api/sessions/{session['id']}/messages", json={"content": "请创建一个 hello.txt 文件"})
    final = wait_status(client, session["id"])
    assert final["status"] == "done", final.get("error")
    assert (workspace / "hello.txt").is_file()
    tool_events = [
        event
        for event in client.get(f"/api/sessions/{session['id']}/events").json()["data"]
        if event["type"] in ("tool.start", "tool.end")
    ]
    assert any(event["payload"].get("tool") == "write_file" for event in tool_events)
    artifacts = client.get(f"/api/sessions/{session['id']}/artifacts").json()["data"]
    assert any(item["kind"] == "change" for item in artifacts)
    tree = client.get("/api/workspace/tree", params={"workspace": str(workspace)}).json()["data"]
    assert any(item["path"] == "hello.txt" for item in tree["items"])


def test_approval_flow_and_resolution(client, tmp_path):
    workspace = tmp_path / "approval"
    workspace.mkdir()
    session = client.post(
        "/api/sessions",
        json={"kind": "dev", "title": "needs approval", "workspace": str(workspace), "gate_mode": "ask"},
    ).json()["data"]
    client.post(f"/api/sessions/{session['id']}/messages", json={"content": "请创建一个 approved.txt 文件"})
    deadline = time.time() + 8
    approval = None
    while time.time() < deadline:
        pending = client.get("/api/approvals", params={"status": "pending", "session_id": session["id"]}).json()["data"]
        if pending:
            approval = pending[0]
            break
        time.sleep(0.08)
    assert approval is not None
    assert approval["tool"] == "write_file"
    assert "hello" in approval["preview"] or "approved.txt" in approval["preview"] or approval["preview"]
    resolved = client.post(f"/api/approvals/{approval['id']}/resolve", json={"approved": True, "reason": "test"})
    assert resolved.status_code == 200
    final = wait_status(client, session["id"])
    assert final["status"] == "done", final.get("error")
    assert (workspace / "approved.txt").is_file()


def test_session_lifecycle_and_events(client):
    session = client.post("/api/sessions", json={"kind": "general", "title": "lifecycle"}).json()["data"]
    renamed = client.patch(f"/api/sessions/{session['id']}", json={"title": "renamed"}).json()["data"]
    assert renamed["title"] == "renamed"
    hidden = client.delete(f"/api/sessions/{session['id']}").json()["data"]
    assert hidden["hidden"] == session["id"]
    unhidden = client.post(f"/api/sessions/{session['id']}/unhide").json()["data"]
    assert unhidden["hidden"] == 0
    cleared = client.post(f"/api/sessions/{session['id']}/clear")
    assert cleared.status_code == 200
    purged = client.delete(f"/api/sessions/{session['id']}/purge")
    assert purged.status_code == 200
    missing = client.get(f"/api/sessions/{session['id']}").json()
    assert missing["code"] == 404


def test_patch_session_model_updates_requested_meta(client):
    session = client.post(
        "/api/sessions",
        json={"kind": "general", "provider": "mock", "model": "mock-deterministic"},
    ).json()["data"]
    updated = client.patch(
        f"/api/sessions/{session['id']}", json={"provider": "zhipu", "model": "glm-5.4"}
    ).json()["data"]
    expected_provider, expected_model = resolve("zhipu", "glm-5.4")
    assert updated["provider"] == expected_provider
    assert updated["model"] == expected_model
    meta = json.loads(updated["meta"])
    assert meta["requested_provider"] == expected_provider
    assert meta["requested_model"] == expected_model
    assert client.delete(f"/api/sessions/{session['id']}/purge").status_code == 200


def test_settings_and_usage(client):
    current = client.get("/api/settings").json()["data"]
    assert "gate" in current
    assert current["theme"] == "light"
    saved = client.put("/api/settings/gate", json={"mode": "allow_list", "allow": ["write_file"]}).json()["data"]
    assert saved["mode"] == "allow_list"
    target = client.put("/api/settings/workspace", json={"workspace": ""}).json()["data"]
    assert target["workspace"] == ""
    today = client.get("/api/usage/today").json()["data"]
    assert "prompt_tokens" in today
    assert client.get("/api/usage/export.csv").status_code == 200


def test_plugin_toggle_persists(client):
    plugins = client.get("/api/plugins").json()["data"]
    name = "embodied" if any(item["name"] == "embodied" for item in plugins) else "coding"
    result = client.post(f"/api/plugins/{name}/toggle", json={"enabled": True}).json()["data"]
    assert result["enabled"] is True
    assert result["restart_required"] is False
    plugins = client.get("/api/plugins").json()["data"]
    toggled = next(item for item in plugins if item["name"] == name)
    assert toggled["enabled"] is True
    assert toggled["loaded"] is True


def test_ask_user_pauses_and_resumes_same_task(client, tmp_path):
    workspace = tmp_path / "ask-user"
    workspace.mkdir()
    session = client.post(
        "/api/sessions",
        json={"kind": "dev", "title": "interactive question", "workspace": str(workspace), "gate_mode": "ask"},
    ).json()["data"]
    client.post(f"/api/sessions/{session['id']}/messages", json={"content": "请先确认是否继续执行，只做分析"})
    deadline = time.time() + 8
    pending = None
    while time.time() < deadline:
        detail = client.get(f"/api/sessions/{session['id']}").json()["data"]["session"]
        if detail.get("pending"):
            pending = detail["pending"]
            break
        time.sleep(0.08)
    assert pending and pending.get("tool") == "ask_user", pending
    assert pending["args"]["options"] == ["继续", "停止"]
    assert client.get(f"/api/sessions/{session['id']}").json()["data"]["session"]["status"] == "waiting_input"
    resolved = client.post(
        f"/api/approvals/{pending['approval_id']}/resolve", json={"approved": True, "reason": "继续"}
    )
    assert resolved.status_code == 200
    final = wait_status(client, session["id"])
    assert final["status"] == "done", final.get("error")
    messages = client.get(f"/api/sessions/{session['id']}/messages").json()["data"]
    tool_messages = [message for message in messages if message["role"] == "tool"]
    assert any("继续" in (message.get("content") or "") for message in tool_messages)


def test_orchestrator_allows_non_git_workspace(client, tmp_path):
    workspace = tmp_path / "not-git"
    workspace.mkdir()
    response = client.post(
        "/api/orchestrations",
        json={
            "goal": "build something",
            "workspace": str(workspace),
            "tasks": [
                {
                    "id": "only",
                    "role": "backend",
                    "title": "Only task",
                    "instruction": "Update README.",
                    "depends_on": [],
                }
            ],
        },
    )
    body = response.json()
    assert body["code"] == 200, body
    assert body["data"]["id"]


def test_purge_all_sessions(client):
    ids = []
    for index in range(2):
        session = client.post("/api/sessions", json={"kind": "general", "title": f"bulk-{index}"}).json()["data"]
        client.post(f"/api/sessions/{session['id']}/messages", json={"content": f"message-{index}"})
        ids.append(session["id"])
    result = client.delete("/api/sessions")
    assert result.status_code == 200
    assert result.json()["data"]["purged"] >= 2
    for session_id in ids:
        assert client.get(f"/api/sessions/{session_id}").json()["code"] == 404
    assert client.get(f"/api/sessions/{ids[0]}/messages").json()["data"] == []
    assert client.get("/api/sessions").json()["data"] == []


def test_strict_route_setting(client):
    assert client.put('/api/settings/strict_route', json={'value': '1'}).json()['code'] == 200
    assert client.get('/api/settings').json()['data']['strict_route'] == '1'
    client.put('/api/settings/strict_route', json={'value': '0'})


def test_strict_route_blocks_mock_fallback(client):
    client.put('/api/settings/strict_route', json={'value': '1'})
    try:
        session = client.post(
            '/api/sessions',
            json={'kind': 'general', 'title': 'strict route', 'provider': 'aliyun', 'model': 'qwen-plus'},
        ).json()['data']
        client.post(f"/api/sessions/{session['id']}/messages", json={'content': 'hello'})
        final = wait_status(client, session['id'])
        assert final['status'] == 'error'
        assert 'strict route' in (final.get('error') or '').lower()
    finally:
        client.put('/api/settings/strict_route', json={'value': '0'})


def test_update_endpoints_require_confirmation(client):
    status = client.get("/api/update/status")
    assert status.status_code == 200
    assert status.json()["code"] == 200
    blocked = client.post("/api/update/apply", json={"confirm": False})
    assert blocked.status_code == 200
    assert blocked.json()["code"] != 200


def test_create_session_rejects_missing_workspace_without_creating_it(client, tmp_path):
    missing = tmp_path / "stale" / "voice-sandbox"
    result = client.post(
        "/api/sessions", json={"kind": "auto", "workspace": str(missing)}
    ).json()
    assert result["code"] != 200
    assert not missing.exists()
    assert not (tmp_path / "stale").exists()


def test_patch_session_only_rebuilds_its_own_deleted_workspace(client, tmp_path):
    own = tmp_path / "own-workspace"
    own.mkdir()
    session = client.post(
        "/api/sessions", json={"kind": "auto", "workspace": str(own)}
    ).json()["data"]
    own.rmdir()
    other = tmp_path / "other-missing"
    rejected = client.patch(
        f"/api/sessions/{session['id']}", json={"workspace": str(other)}
    ).json()
    assert rejected["code"] != 200
    assert not other.exists()
    rebuilt = client.patch(
        f"/api/sessions/{session['id']}", json={"workspace": str(own)}
    ).json()["data"]
    assert own.is_dir()
    assert json.loads(rebuilt["meta"])["workspace_recreated"] is True
    assert client.delete(f"/api/sessions/{session['id']}/purge").status_code == 200
