from __future__ import annotations

import asyncio
import json

from core import delivery
from core.harness import harness_instance


def _contract(allow_deploy: bool) -> dict:
    return {
        "tier": "T2",
        "intent": "artifact_build",
        "allow_write": True,
        "allow_deploy": allow_deploy,
        "acceptance": ["deliverable_written"] + (["deploy_contract"] if allow_deploy else []),
        "assumptions": [],
    }


def _write_stale_deploy_info(workspace):
    (workspace / "deploy-info.json").write_text(
        json.dumps(
            {
                "url": "http://127.0.0.1:8099/",
                "host": "127.0.0.1",
                "port": 8099,
                "pid": 22944,
                "start_command": "python -m http.server 8099 --directory D:\\Env",
            }
        ),
        encoding="utf-8",
    )


def test_non_deploy_task_never_adopts_stale_deploy_info(client, tmp_path):
    harness = harness_instance()
    workspace = tmp_path / "ws"
    workspace.mkdir()
    _write_stale_deploy_info(workspace)
    session = asyncio.run(
        harness.manager.create_session(
            kind="dev",
            title="plan no deploy",
            provider="mock",
            model="mock-deterministic",
            workspace=str(workspace),
        )
    )

    async def go():
        await harness.runtime._ensure_task_summary(
            session["id"],
            "r_no_deploy",
            session,
            {
                "contract": _contract(False),
                "output_targets": [],
                "delivery_since": 0.0,
                "total_steps": 3,
                "shell_calls": ["dir /b", "powershell -NoProfile -Command \"Get-ChildItem\""],
            },
            status="done",
            error="",
        )

    asyncio.run(go())
    session_detail = client.get(f"/api/sessions/{session['id']}").json()["data"]["session"]
    saved = json.loads(session_detail["delivery_json"])
    assert saved["deploy_expected"] is False
    assert saved["deploy_requested"] is False
    assert saved["access"]["deploy_url"] == ""
    assert saved["access"]["served_urls"] == []
    assert saved["candidates"] == []
    assert saved["contract"] == {"ok": True, "issues": []}
    messages = client.get(f"/api/sessions/{session['id']}/messages").json()["data"]
    summary = messages[-1]["content"]
    assert "任务收尾总结" in summary
    assert "8099" not in summary
    assert "访问链接" not in summary


def test_deploy_task_keeps_access_fields(client, tmp_path):
    harness = harness_instance()
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "deploy-info.json").write_text(
        json.dumps(
            {
                "url": "http://127.0.0.1:24080/",
                "host": "127.0.0.1",
                "port": 24080,
                "pid": 999999,
                "start_command": "python -m http.server 24080",
            }
        ),
        encoding="utf-8",
    )
    session = asyncio.run(
        harness.manager.create_session(
            kind="dev",
            title="deploy task",
            provider="mock",
            model="mock-deterministic",
            workspace=str(workspace),
        )
    )

    async def go():
        await harness.runtime._ensure_task_summary(
            session["id"],
            "r_deploy",
            session,
            {
                "contract": _contract(True),
                "output_targets": [str(workspace)],
                "delivery_since": 0.0,
                "total_steps": 3,
                "shell_calls": ["python -m http.server 24080"],
            },
            status="done",
            error="",
        )

    asyncio.run(go())
    session_detail = client.get(f"/api/sessions/{session['id']}").json()["data"]["session"]
    saved = json.loads(session_detail["delivery_json"])
    assert saved["deploy_expected"] is True
    assert saved["deploy_requested"] is True
    assert saved["access"]["deploy_url"] == "http://127.0.0.1:24080/", saved


def test_run_started_service_detection():
    runtime = harness_instance().runtime
    assert runtime._run_started_service(["python -m http.server 24080"])
    assert runtime._run_started_service(["echo python -m http.server 8099"])
    assert runtime._run_started_service(["npm run dev"])
    assert not runtime._run_started_service(["dir /b", "python -c \"print(1)\"", "pytest -q"])


def test_render_delivery_lines_respects_deploy_expected_flag():
    base = {
        "deploy_expected": False,
        "access": {
            "deploy_url": "http://127.0.0.1:8099/",
            "served_urls": ["http://127.0.0.1:8099/"],
            "state": "stopped",
            "verified": False,
            "port": 8099,
        },
    }
    assert delivery.render_delivery_lines(base) == []
    assert delivery.primary_links(base) == []
    legacy = dict(base)
    legacy.pop("deploy_expected")
    lines = "\n".join(delivery.render_delivery_lines(legacy))
    assert "8099" in lines
