from __future__ import annotations

import asyncio
import json
import subprocess
import time

from harness import orchestrator


class _PlanGateway:
    def __init__(self, text):
        self.text = text

    async def complete_text(self, provider, model, messages, thinking="off"):
        return self.text


class _PlanHarness:
    def __init__(self, text):
        self.gateway = _PlanGateway(text)


def _git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True)


def test_orchestrator_end_to_end(client, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init").returncode == 0
    _git(repo, "config", "user.email", "haoyuan@example.com")
    _git(repo, "config", "user.name", "HaoYuan Test")
    (repo / "README.md").write_text("# demo\n", encoding="utf-8")
    _git(repo, "add", ".")
    assert _git(repo, "commit", "-m", "initial").returncode == 0

    response = client.post(
        "/api/orchestrations",
        json={
            "goal": "Add a small feature with tests",
            "workspace": str(repo),
            "tasks": [
                {
                    "id": "t1",
                    "role": "backend",
                    "title": "Backend change",
                    "instruction": "Describe the backend plan and update README.",
                    "depends_on": [],
                },
                {
                    "id": "t2",
                    "role": "test",
                    "title": "Verify",
                    "instruction": "Verify the change.",
                    "depends_on": ["t1"],
                },
            ],
        },
    )
    body = response.json()
    assert body["code"] == 200, body
    oid = body["data"]["id"]
    deadline = time.time() + 20
    final = None
    while time.time() < deadline:
        detail = client.get(f"/api/orchestrations/{oid}").json()["data"]
        final = detail
        if detail["status"] in ("done", "error"):
            break
        time.sleep(0.25)
    assert final is not None
    assert final["status"] == "done", final
    assert all(task["status"] == "done" for task in final["tasks"])
    assert final["metrics"]


def test_orchestrator_accepts_non_git_workspace(client, tmp_path):
    workspace = tmp_path / "plain"
    workspace.mkdir()
    (workspace / "README.md").write_text("# plain\n", encoding="utf-8")

    response = client.post(
        "/api/orchestrations",
        json={
            "goal": "Work in a plain, non-git folder",
            "workspace": str(workspace),
            "tasks": [
                {
                    "id": "t1",
                    "role": "backend",
                    "title": "Plain change",
                    "instruction": "Update README with a short note.",
                    "depends_on": [],
                }
            ],
        },
    )
    body = response.json()
    assert body["code"] == 200, body
    oid = body["data"]["id"]

    deadline = time.time() + 20
    final = None
    while time.time() < deadline:
        detail = client.get(f"/api/orchestrations/{oid}").json()["data"]
        final = detail
        if detail["status"] in ("done", "error"):
            break
        time.sleep(0.25)
    assert final is not None
    assert final["status"] == "done", final
    task = final["tasks"][0]
    assert task["worktree"] == ""
    assert task["branch"] == ""

def test_orchestrator_lists_by_origin_session(client, tmp_path):
    workspace = tmp_path / "origin-plain"
    workspace.mkdir()
    (workspace / "README.md").write_text("# origin\n", encoding="utf-8")
    response = client.post(
        "/api/orchestrations",
        json={
            "goal": "Origin session team",
            "workspace": str(workspace),
            "origin_session_id": "s_origin_demo",
            "tasks": [
                {
                    "id": "only",
                    "role": "backend",
                    "title": "Origin task",
                    "instruction": "Update README.",
                    "depends_on": [],
                }
            ],
        },
    )
    body = response.json()
    assert body["code"] == 200, body
    listed = client.get(
        "/api/orchestrations", params={"session_id": "s_origin_demo", "include_tasks": True}
    ).json()["data"]
    card = next((item for item in listed if item["id"] == body["data"]["id"]), None)
    assert card is not None
    assert card["origin_session_id"] == "s_origin_demo"
    assert card["tasks"][0]["title"] == "Origin task"

def test_plan_agents_accepts_model_multi_plan():
    payload = {
        "mode": "multi",
        "reason": "backend and frontend can proceed in parallel",
        "tasks": [
            {"id": "be", "role": "backend", "title": "Backend", "instruction": "Implement the API.", "depends_on": []},
            {"id": "fe", "role": "frontend", "title": "Frontend", "instruction": "Build the page.", "depends_on": []},
            {"id": "qa", "role": "test", "title": "Verify", "instruction": "Run tests.", "depends_on": ["be", "fe"]},
        ],
    }
    result = asyncio.run(
        orchestrator.plan_agents(_PlanHarness(json.dumps(payload)), "Build a dashboard", "mock", "mock-deterministic")
    )
    assert result["mode"] == "multi"
    assert [task["id"] for task in result["tasks"]] == ["be", "fe", "qa"]
    assert result["tasks"][2]["depends_on"] == ["be", "fe"]


def test_plan_agents_model_can_choose_single_for_smalltalk():
    payload = {"mode": "single", "reason": "greeting"}
    result = asyncio.run(
        orchestrator.plan_agents(_PlanHarness(json.dumps(payload)), "hi", "mock", "mock-deterministic")
    )
    assert result["mode"] == "single"
    assert result["reason"] == "greeting"


def test_plan_agents_single_from_mentions_returns_chosen_role():
    payload = {"mode": "single", "reason": "one role is enough", "role": "general"}
    result = asyncio.run(
        orchestrator.plan_agents(
            _PlanHarness(json.dumps(payload)),
            "Summarise this",
            "mock",
            "mock-deterministic",
            ["coding", "general"],
            "coding",
        )
    )
    assert result["mode"] == "single"
    assert result["role"] == "general"


def test_plan_agents_single_maps_unknown_role_to_roster():
    payload = {"mode": "single", "reason": "fallback"}
    result = asyncio.run(
        orchestrator.plan_agents(
            _PlanHarness(json.dumps(payload)),
            "Summarise this",
            "mock",
            "mock-deterministic",
            ["coding", "general"],
            "coding",
        )
    )
    assert result["mode"] == "single"
    assert result["role"] in ("coding", "general")


def test_plan_agents_multi_with_one_task_collapses_to_single():
    payload = {
        "mode": "multi",
        "reason": "one task only",
        "tasks": [{"id": "t1", "role": "general", "title": "Only", "instruction": "Do it.", "depends_on": []}],
    }
    result = asyncio.run(
        orchestrator.plan_agents(_PlanHarness(json.dumps(payload)), "Do one thing", "mock", "mock-deterministic")
    )
    assert result["mode"] == "single"


def test_plan_agents_invalid_output_falls_back_to_single():
    result = asyncio.run(
        orchestrator.plan_agents(_PlanHarness("not json"), "Build something", "mock", "mock-deterministic")
    )
    assert result["mode"] == "single"
    assert result["source"] == "fallback"


def test_normalize_plan_tasks_sanitizes_ids_and_dependencies():
    raw = [
        {"id": "Backend API", "role": "backend", "title": "API", "instruction": "Do API.", "depends_on": []},
        {"id": "QA / verify", "role": "test", "title": "QA", "instruction": "Verify.", "depends_on": ["Backend API"]},
    ]
    tasks = orchestrator._normalize_plan_tasks(raw)
    assert [task["id"] for task in tasks] == ["Backend-API", "QA-verify"]
    assert tasks[1]["depends_on"] == ["Backend-API"]


def test_orchestration_records_goal_and_result_in_origin_session(client, tmp_path):
    workspace = tmp_path / "origin-context"
    workspace.mkdir()
    (workspace / "README.md").write_text("# origin context\n", encoding="utf-8")
    session = client.post("/api/sessions", json={"kind": "general", "title": "origin context"}).json()["data"]
    response = client.post(
        "/api/orchestrations",
        json={
            "goal": "Origin goal",
            "workspace": str(workspace),
            "origin_session_id": session["id"],
            "tasks": [
                {
                    "id": "only",
                    "role": "backend",
                    "title": "Origin task",
                    "instruction": "Update README.",
                    "depends_on": [],
                }
            ],
        },
    )
    body = response.json()
    assert body["code"] == 200, body
    oid = body["data"]["id"]
    deadline = time.time() + 20
    while time.time() < deadline:
        detail = client.get(f"/api/orchestrations/{oid}").json()["data"]
        if detail["status"] in ("done", "error"):
            break
        time.sleep(0.25)
    messages = client.get(f"/api/sessions/{session['id']}/messages").json()["data"]
    contents = [str(message.get("content") or "") for message in messages]
    assert any(message["role"] == "user" and message["content"] == "Origin goal" for message in messages)
    assert any("Origin task" in content for content in contents)
    assert any(message.get("tool_name") == f"orch-goal:{oid}" for message in messages)
    assert any(message.get("tool_name") == f"orch-start:{oid}" for message in messages)
    assert any(message.get("tool_name") == f"orch-summary:{oid}" for message in messages)
    events = client.get(f"/api/sessions/{session['id']}/events").json()["data"]
    goal_events = [
        event for event in events
        if event["type"] == "message.saved"
        and event["payload"].get("role") == "user"
        and event["payload"].get("content") == "Origin goal"
    ]
    assert goal_events and goal_events[0]["payload"].get("msg_id")
    start_events = [
        event for event in events
        if event["type"] == "message.saved"
        and event["payload"].get("role") == "system"
        and "Origin task" in str(event["payload"].get("content") or "")
    ]
    assert start_events and start_events[0]["payload"].get("msg_id")


def test_orchestration_workers_run_with_auto_approval(client, tmp_path):
    workspace = tmp_path / "auto-approve"
    workspace.mkdir()
    (workspace / "README.md").write_text("# auto approve\n", encoding="utf-8")
    response = client.post(
        "/api/orchestrations",
        json={
            "goal": "Auto approve tools",
            "workspace": str(workspace),
            "tasks": [
                {
                    "id": "only",
                    "role": "backend",
                    "title": "Auto approve",
                    "instruction": "Update README.",
                    "depends_on": [],
                }
            ],
        },
    )
    body = response.json()
    assert body["code"] == 200, body
    task = body["data"]["tasks"][0]
    session = client.get(f"/api/sessions/{task['session_id']}").json()["data"]["session"]
    assert session["gate_mode"] == "allow_all"


def test_orchestration_append_instruction(client, tmp_path):
    workspace = tmp_path / "append"
    workspace.mkdir()
    (workspace / "README.md").write_text("# append\n", encoding="utf-8")
    session = client.post("/api/sessions", json={"kind": "general", "title": "append"}).json()["data"]
    response = client.post(
        "/api/orchestrations",
        json={
            "goal": "Append goal",
            "workspace": str(workspace),
            "origin_session_id": session["id"],
            "tasks": [
                {
                    "id": "only",
                    "role": "backend",
                    "title": "Append task",
                    "instruction": "Update README.",
                    "depends_on": [],
                }
            ],
        },
    )
    body = response.json()
    assert body["code"] == 200, body
    oid = body["data"]["id"]
    appended = client.post(
        f"/api/orchestrations/{oid}/append", json={"instruction": "Also add tests."}
    ).json()
    assert appended["code"] == 200, appended
    assert appended["data"]["applied"]
    messages = client.get(f"/api/sessions/{session['id']}/messages").json()["data"]
    assert any(message["content"] == "Also add tests." for message in messages)
    detail = client.get(f"/api/orchestrations/{oid}").json()["data"]
    task = detail["tasks"][0]
    if appended["data"]["applied"][0]["mode"] == "queued":
        assert "Also add tests." in task["instruction"]
    else:
        worker = client.get(f"/api/sessions/{task['session_id']}/messages").json()["data"]
        assert any("Also add tests." in str(message.get("content") or "") for message in worker)


def test_orchestration_blocks_dependents_of_failed_task(client, tmp_path):
    workspace = tmp_path / "blocked"
    workspace.mkdir()
    (workspace / "README.md").write_text("# blocked\n", encoding="utf-8")
    response = client.post(
        "/api/orchestrations",
        json={
            "goal": "Blocked dependency",
            "workspace": str(workspace),
            "tasks": [
                {"id": "t1", "role": "backend", "title": "First", "instruction": "Do first.", "depends_on": []},
                {"id": "t2", "role": "test", "title": "Second", "instruction": "Do second.", "depends_on": ["t1"]},
            ],
        },
    )
    body = response.json()
    assert body["code"] == 200, body
    oid = body["data"]["id"]
    tasks = body["data"]["tasks"]
    first = next(task for task in tasks if task["seq"] == 0)
    marked = client.post(
        f"/api/orchestrations/{oid}/tasks/{first['id']}",
        json={"status": "error", "result": "boom"},
    ).json()
    assert marked["code"] == 200, marked
    detail = client.get(f"/api/orchestrations/{oid}").json()["data"]
    second = next(task for task in detail["tasks"] if task["seq"] == 1)
    assert second["status"] == "error"
    assert "dependency failed" in second["result"]
    assert detail["status"] in ("done", "error")


def test_orchestration_append_can_target_one_task(client, tmp_path):
    workspace = tmp_path / "targeted-append"
    workspace.mkdir()
    (workspace / "README.md").write_text("# targeted\n", encoding="utf-8")
    response = client.post(
        "/api/orchestrations",
        json={
            "goal": "Targeted append",
            "workspace": str(workspace),
            "tasks": [
                {"id": "t1", "role": "backend", "title": "First", "instruction": "Do first.", "depends_on": []},
                {"id": "t2", "role": "test", "title": "Second", "instruction": "Do second.", "depends_on": ["t1"]},
            ],
        },
    )
    body = response.json()
    assert body["code"] == 200, body
    oid = body["data"]["id"]
    second = next(task for task in body["data"]["tasks"] if task["seq"] == 1)
    appended = client.post(
        f"/api/orchestrations/{oid}/append",
        json={"instruction": "Targeted requirement.", "task_ids": [second["id"]]},
    ).json()
    assert appended["code"] == 200, appended
    assert appended["data"]["applied"][0]["task_id"] == second["id"]
    detail = client.get(f"/api/orchestrations/{oid}").json()["data"]
    first_task = next(task for task in detail["tasks"] if task["seq"] == 0)
    second_task = next(task for task in detail["tasks"] if task["seq"] == 1)
    assert "Targeted requirement." not in (first_task.get("instruction") or "")
    if appended["data"]["applied"][0]["mode"] == "queued":
        assert "Targeted requirement." in second_task["instruction"]


def test_orchestration_stop_marks_tasks_and_summarizes(client, tmp_path):
    workspace = tmp_path / "stop"
    workspace.mkdir()
    (workspace / "README.md").write_text("# stop\n", encoding="utf-8")
    session = client.post("/api/sessions", json={"kind": "general", "title": "stop"}).json()["data"]
    response = client.post(
        "/api/orchestrations",
        json={
            "goal": "Stop goal",
            "workspace": str(workspace),
            "origin_session_id": session["id"],
            "tasks": [
                {"id": "t1", "role": "backend", "title": "First", "instruction": "Do first.", "depends_on": []},
                {"id": "t2", "role": "test", "title": "Second", "instruction": "Do second.", "depends_on": ["t1"]},
            ],
        },
    )
    body = response.json()
    assert body["code"] == 200, body
    oid = body["data"]["id"]
    stopped = client.post(f"/api/orchestrations/{oid}/stop").json()
    assert stopped["code"] == 200, stopped
    assert stopped["data"]["stopped"] is True
    detail = client.get(f"/api/orchestrations/{oid}").json()["data"]
    assert detail["status"] == "error"
    assert all(task["status"] in ("done", "error") for task in detail["tasks"])
    messages = client.get(f"/api/sessions/{session['id']}/messages").json()["data"]
    assert any(message.get("tool_name") == f"orch-summary:{oid}" for message in messages)


def test_origin_gate_change_propagates_to_workers(client, tmp_path):
    workspace = tmp_path / "gate-propagation"
    workspace.mkdir()
    (workspace / "README.md").write_text("# gate\n", encoding="utf-8")
    session = client.post("/api/sessions", json={"kind": "general", "title": "gate"}).json()["data"]
    response = client.post(
        "/api/orchestrations",
        json={
            "goal": "Gate goal",
            "workspace": str(workspace),
            "origin_session_id": session["id"],
            "tasks": [
                {"id": "t1", "role": "backend", "title": "First", "instruction": "Do it.", "depends_on": []},
            ],
        },
    )
    body = response.json()
    assert body["code"] == 200, body
    worker = body["data"]["tasks"][0]
    worker_id = worker["session_id"]
    client.patch(f"/api/sessions/{worker_id}", json={"gate_mode": "ask"}).json()
    updated = client.patch(f"/api/sessions/{session['id']}", json={"gate_mode": "allow_all"}).json()
    assert updated["code"] == 200, updated
    propagated = client.get(f"/api/sessions/{worker_id}").json()["data"]["session"]
    assert propagated["gate_mode"] == "allow_all"


def test_session_auto_model_keeps_auto_request(client):
    session = client.post("/api/sessions", json={"kind": "general", "title": "auto model"}).json()["data"]
    patched = client.patch(
        f"/api/sessions/{session['id']}", json={"provider": "auto", "model": "auto"}
    ).json()
    assert patched["code"] == 200, patched
    updated = patched["data"]
    assert updated["provider"] and updated["model"]
    meta = json.loads(updated.get("meta") or "{}")
    assert meta.get("requested_provider") == "auto"
    assert meta.get("requested_model") == "auto"


def test_plan_agents_clamps_roles_to_team_members():
    payload = {
        "mode": "multi",
        "reason": "split work",
        "tasks": [
            {"id": "a", "role": "backend", "title": "Backend", "instruction": "do backend", "depends_on": []},
            {"id": "b", "role": "unknown-role", "title": "Other", "instruction": "do other", "depends_on": []},
        ],
    }
    result = asyncio.run(
        orchestrator.plan_agents(
            _PlanHarness(json.dumps(payload)), "Build it", "mock", "mock-deterministic",
            ["coding", "general"], "coding",
        )
    )
    assert result["mode"] == "multi"
    assert all(task["role"] in ("coding", "general") for task in result["tasks"])


def test_plan_agents_with_roster_still_respects_single_choice():
    payload = {"mode": "single", "reason": "just a greeting"}
    result = asyncio.run(
        orchestrator.plan_agents(
            _PlanHarness(json.dumps(payload)), "你好", "mock", "mock-deterministic",
            ["general", "coding"], "general",
        )
    )
    assert result["mode"] == "single"
    assert result["reason"] == "just a greeting"


def test_plan_agents_maps_coding_roles_to_capable_member():
    payload = {
        "mode": "multi",
        "reason": "backend and tests",
        "tasks": [
            {"id": "be", "role": "backend", "title": "Backend", "instruction": "do backend", "depends_on": []},
            {"id": "qa", "role": "test", "title": "QA", "instruction": "run tests", "depends_on": ["be"]},
            {"id": "doc", "role": "docs", "title": "Docs", "instruction": "write docs", "depends_on": []},
        ],
    }
    result = asyncio.run(
        orchestrator.plan_agents(
            _PlanHarness(json.dumps(payload)), "Build it", "mock", "mock-deterministic",
            ["general", "coding"], "coding",
        )
    )
    roles = [task["role"] for task in result["tasks"]]
    assert roles[0] == "coding"
    assert roles[1] == "coding"
    assert roles[2] == "general"


def test_get_orchestration_reconciles_stale_running_task(client, tmp_path):
    import os
    import sqlite3

    workspace = tmp_path / "stale-plain"
    workspace.mkdir()
    (workspace / "README.md").write_text("# stale\n", encoding="utf-8")
    body = client.post(
        "/api/orchestrations",
        json={
            "goal": "Reconcile a lost worker event",
            "workspace": str(workspace),
            "tasks": [
                {"id": "only", "role": "backend", "title": "Only", "instruction": "noop", "depends_on": []}
            ],
        },
    ).json()
    assert body["code"] == 200, body
    oid = body["data"]["id"]
    task = body["data"]["tasks"][0]
    deadline = time.time() + 20
    while time.time() < deadline:
        if client.get(f"/api/orchestrations/{oid}").json()["data"]["status"] in ("done", "error"):
            break
        time.sleep(0.1)

    db = os.path.join(os.environ["HAOYUAN_DATA_DIR"], "haoyuan.db")
    con = sqlite3.connect(db)
    try:
        con.execute("UPDATE orchestrations SET status='running', error='' WHERE id=?", (oid,))
        con.execute(
            "UPDATE orchestration_tasks SET status='running', updated_at='2000-01-01 00:00:00' WHERE id=?",
            (task["id"],),
        )
        con.execute("UPDATE sessions SET status='error' WHERE id=?", (task["session_id"],))
        con.commit()
    finally:
        con.close()

    detail = client.get(f"/api/orchestrations/{oid}").json()["data"]
    assert detail["status"] == "error"
    assert detail["tasks"][0]["status"] == "error"
