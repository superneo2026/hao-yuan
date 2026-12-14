from __future__ import annotations

import time


def test_dispatch_proposes_a_plan(client):
    response = client.post(
        "/api/supervisor/dispatch",
        json={"goal": "帮我调研 AI 角色市场并输出一份报告", "teams": []},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 200
    plan = body["data"]
    assert plan["mode"] in ("single", "team")
    assert "budget" in plan
    if plan["mode"] == "team":
        assert plan["team"]
        assert plan["draft"]["members"]
    else:
        assert plan["role"]


def test_adhoc_team_save(client):
    response = client.post(
        "/api/supervisor/adhoc/save",
        json={
            "type": "team",
            "display_name": "临时调研团",
            "lead": "general",
            "members": ["general", "coding"],
            "duties": {"general": "负责调研", "coding": "负责数据处理"},
            "process": "parallel",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["code"] == 200
    assert body["data"]["name"]
    assert body["data"]["team"]["process"] == "parallel"


def test_review_report_and_apply_suggestion(client):
    client.post(
        "/api/roles/create",
        json={"type": "role", "name": "coach-role", "display_name": "教练角色", "instructions": "hi"},
    )

    session = client.post("/api/sessions", json={"kind": "general", "title": "review me"}).json()["data"]
    client.post(f"/api/sessions/{session['id']}/messages", json={"content": "hello"})
    deadline = time.time() + 8
    while time.time() < deadline:
        current = client.get(f"/api/sessions/{session['id']}").json()["data"]["session"]
        if current["status"] in ("done", "error"):
            break
        time.sleep(0.08)

    report = client.post(f"/api/supervisor/review/{session['id']}").json()
    assert report["code"] == 200
    data = report["data"]
    assert data["session_id"] == session["id"]
    assert "metrics" in data
    assert data["metrics"]["status"] in ("done", "error")

    applied = client.post(
        "/api/supervisor/apply-suggestion",
        json={"target": "role", "name": "coach-role", "change": {"effort": "low"}},
    ).json()
    assert applied["code"] == 200
    detail = client.get("/api/roles/role/coach-role").json()["data"]
    assert detail["effort"] == "low"
