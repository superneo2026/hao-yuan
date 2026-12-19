from __future__ import annotations

import asyncio
import os
import time

from core.harness import harness_instance
from core.runtime import task_summary_text


def test_task_summary_text_reports_produced_and_missing(tmp_path):
    out = tmp_path / "plan"
    out.mkdir()
    page = out / "index.html"
    page.write_text(
        "<!DOCTYPE html><html><body><section id='s1'>" + "内容 " * 1500 + "</section></body></html>",
        encoding="utf-8",
    )
    missing = tmp_path / "missing.html"
    state = {
        "output_targets": [str(out), str(missing)],
        "delivery_since": 0.0,
        "total_steps": 65,
        "started_at": time.time() - 718,
        "written_paths": [str(page)],
    }
    text = task_summary_text(
        {"first_question": "做一份 v3 方案", "elapsed_s": 718},
        state,
        "error",
        "no progress: deliverable not created",
    )
    assert "任务收尾总结" in text
    assert "index.html" in text
    assert "missing.html" in text
    assert "no progress" in text
    assert "下一步" in text


def test_task_summary_text_marks_stale_file_as_missing(tmp_path):
    target = tmp_path / "old.html"
    target.write_text("<html></html>", encoding="utf-8")
    os.utime(target, (0, 0))
    state = {
        "output_targets": [str(target)],
        "delivery_since": time.time(),
        "total_steps": 3,
        "started_at": time.time(),
    }
    text = task_summary_text({"first_question": "x"}, state, "error", "boom")
    assert "未完成" in text
    assert "不是本轮生成" in text


def test_ensure_task_summary_persists_on_error(client):
    harness = harness_instance()
    session = asyncio.run(
        harness.manager.create_session(
            kind="plan",
            title="closure summary",
            provider="mock",
            model="mock-deterministic",
            workspace="",
        )
    )

    async def go():
        await harness.runtime._ensure_task_summary(
            session["id"],
            "r_test_closure",
            session,
            {"output_targets": [], "total_steps": 2},
            status="error",
            error="boom",
        )
        return await harness.storage.list_messages_tail(session["id"], limit=5)

    rows = asyncio.run(go())
    assert rows
    assert rows[-1]["role"] == "assistant"
    assert "任务收尾总结" in rows[-1]["content"]
    assert "boom" in rows[-1]["content"]


def test_ensure_task_summary_persists_done_delivery_summary(client):
    harness = harness_instance()
    session = asyncio.run(
        harness.manager.create_session(
            kind="plan",
            title="closure done",
            provider="mock",
            model="mock-deterministic",
            workspace="",
        )
    )

    async def go():
        await harness.runtime._ensure_task_summary(
            session["id"],
            "r_test_done",
            session,
            {"output_targets": [], "total_steps": 2, "final_text": "已经完成并验证。"},
            status="done",
            error="",
        )
        rows = await harness.storage.list_messages_tail(session["id"], limit=5)
        fresh = await harness.storage.get_session(session["id"])
        return rows, fresh

    rows, fresh = asyncio.run(go())
    assert rows and rows[-1]["role"] == "assistant"
    assert "任务收尾总结" in rows[-1]["content"]
    assert rows[-1].get("kind") == "delivery_summary"
    assert "访问链接" in rows[-1]["content"]
    assert '"access"' in (fresh.get("delivery_json") or "")


def test_task_summary_requested_skips_simple_qa():
    from core.runtime import task_summary_requested

    session = {"first_question": "你是什么模型", "plan": "{}"}
    state = {
        "user_text": "你是什么模型",
        "complexity": "simple",
        "casual": True,
        "qa": True,
        "inspect": False,
        "write_required": False,
        "doc_mode": False,
        "output_targets": [],
        "written_paths": [],
        "total_steps": 1,
    }
    assert task_summary_requested(session, state) is False
    assert task_summary_requested({"first_question": "分析这个项目的架构并给出重构方案"}, {}) is True
    # Read-only Q&A stays summary-free even when the prompt scores "complex".
    assert task_summary_requested(session, {**state, "complexity": "complex"}) is False
    assert task_summary_requested(session, {**state, "output_targets": ["/tmp/out.html"]}) is True


def test_task_summary_requested_skips_readonly_explanation_with_shell():
    from core.runtime import task_summary_requested

    text = (
        "D:\\Env\\git-299\\haoyuan-statistics，\n\n"
        "http://127.0.0.1:8190/admin/#/releases，\n"
        "说一下左边的：一键构建并发版，右边的：上传产物发版，\n两者的区别"
    )
    session = {"first_question": text, "plan": "{}"}
    state = {
        "user_text": text,
        "complexity": "complex",
        "casual": False,
        "qa": False,
        "inspect": True,
        "write_required": False,
        "doc_mode": False,
        "escalated": True,
        "output_targets": [],
        "written_paths": [],
        "shell_calls": ["dir /b", "type README.md"],
        "total_steps": 8,
    }
    assert task_summary_requested(session, state) is False
    assert task_summary_requested(session, {**state, "written_paths": ["/tmp/a.py"]}) is True
    assert task_summary_requested(session, {**state, "write_required": True}) is True
    assert task_summary_requested(session, {**state, "doc_mode": True}) is True
    # A non-read-only task that escalated on tool use still gets a summary.
    assert task_summary_requested(
        session, {**state, "inspect": False, "user_text": "部署这个项目"}
    ) is True
    # Error path passes a minimal state carrying just the user text.
    assert task_summary_requested({"plan": ""}, {"user_text": text}) is False
    assert task_summary_requested({"plan": ""}, {"user_text": "部署这个项目"}) is True


def test_error_path_skips_readonly_qa_summary(client, monkeypatch):
    from core.harness import harness_instance

    async def failing_stream(*args, **kwargs):
        raise RuntimeError("provider down")
        yield {}

    monkeypatch.setattr(harness_instance().gateway, "stream", failing_stream)
    text = (
        "D:\\Env\\git-299\\haoyuan-statistics，\n\n"
        "http://127.0.0.1:8190/admin/#/releases，\n"
        "说一下左边的：一键构建并发版，右边的：上传产物发版，\n两者的区别"
    )
    session = client.post(
        "/api/sessions",
        json={
            "kind": "dev",
            "title": "readonly error",
            "provider": "mock",
            "model": "mock-deterministic",
            "workspace": "",
            "gate_mode": "allow_all",
        },
    ).json()["data"]
    try:
        client.post(f"/api/sessions/{session['id']}/messages", json={"content": text})
        deadline = time.time() + 15
        final = None
        while time.time() < deadline:
            final = client.get(f"/api/sessions/{session['id']}").json()["data"]["session"]
            if final["status"] in ("done", "error"):
                break
            time.sleep(0.1)
        assert final and final["status"] == "error"
        rows = client.get(f"/api/sessions/{session['id']}/messages").json()["data"]
        assert not any(row.get("kind") == "delivery_summary" for row in rows)
        assert not any("任务收尾总结" in (row.get("content") or "") for row in rows)
    finally:
        client.delete(f"/api/sessions/{session['id']}/purge")


def test_ensure_task_summary_skips_simple_qa(client):
    harness = harness_instance()
    session = asyncio.run(
        harness.manager.create_session(
            kind="general",
            title="simple qa",
            provider="mock",
            model="mock-deterministic",
            workspace="",
        )
    )
    asyncio.run(
        harness.storage.add_message(session["id"], "", "user", "你是什么模型")
    )

    async def go():
        await harness.runtime._ensure_task_summary(
            session["id"],
            "r_test_simple_qa",
            session,
            {
                "user_text": "你是什么模型",
                "complexity": "simple",
                "casual": True,
                "qa": True,
                "output_targets": [],
                "written_paths": [],
                "total_steps": 1,
                "started_at": time.time() - 4,
            },
            status="done",
            error="",
        )
        rows = await harness.storage.list_messages_tail(session["id"], limit=8)
        fresh = await harness.storage.get_session(session["id"])
        return rows, fresh

    rows, fresh = asyncio.run(go())
    assert not any(row.get("kind") == "delivery_summary" for row in rows)
    assert not any("任务收尾总结" in (row.get("content") or "") for row in rows)
    assert not (fresh.get("delivery_json") or "").strip()


def test_ensure_task_summary_skips_escalated_readonly_inspection(client):
    harness = harness_instance()
    text = (
        "D:\\Env\\git-299\\haoyuan-statistics，\n\n"
        "http://127.0.0.1:8190/admin/#/releases，\n"
        "说一下左边的：一键构建并发版，右边的：上传产物发版，\n两者的区别"
    )
    session = asyncio.run(
        harness.manager.create_session(
            kind="dev",
            title="readonly explanation",
            provider="mock",
            model="mock-deterministic",
            workspace="",
        )
    )
    asyncio.run(harness.storage.add_message(session["id"], "", "user", text))

    async def go():
        await harness.runtime._ensure_task_summary(
            session["id"],
            "r_test_readonly_escalated",
            session,
            {
                "user_text": text,
                "complexity": "complex",
                "casual": False,
                "qa": False,
                "inspect": True,
                "write_required": False,
                "doc_mode": False,
                "escalated": True,
                "output_targets": [],
                "written_paths": [],
                "shell_calls": ["dir /b", "type README.md"],
                "total_steps": 10,
                "started_at": time.time() - 140,
                "final_text": "两者的区别是……",
            },
            status="done",
            error="",
        )
        rows = await harness.storage.list_messages_tail(session["id"], limit=8)
        fresh = await harness.storage.get_session(session["id"])
        return rows, fresh

    rows, fresh = asyncio.run(go())
    assert not any(row.get("kind") == "delivery_summary" for row in rows)
    assert not any("任务收尾总结" in (row.get("content") or "") for row in rows)
    assert not (fresh.get("delivery_json") or "").strip()
