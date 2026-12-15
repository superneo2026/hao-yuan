from __future__ import annotations

import json

from core import delivery, outcome


def _deploy_info(project, data):
    project.mkdir(parents=True, exist_ok=True)
    (project / "deploy-info.json").write_text(json.dumps(data), encoding="utf-8")


def test_resolver_prefers_deploy_info_over_script_without_port_args(tmp_path):
    project = tmp_path / "site"
    _deploy_info(
        project,
        {"url": "http://127.0.0.1:20668/", "host": "127.0.0.1", "port": 20668, "pid": 30396},
    )
    result = delivery.resolve_delivery(
        ["python start_server.py"], str(tmp_path), [str(project)], probe=False
    )
    access = result["access"]
    assert access["deploy_url"] == "http://127.0.0.1:20668/"
    assert access["source"] == "deploy-info.json"
    assert access["port"] == 20668
    assert access["pid"] == 30396
    assert "http://127.0.0.1:20668/" in access["served_urls"]
    assert delivery.primary_links(result) == ["http://127.0.0.1:20668/"]


def test_resolver_keeps_stopped_deploy_info_url_and_state(tmp_path):
    project = tmp_path / "discussion"
    _deploy_info(
        project,
        {
            "host": "127.0.0.1",
            "port": 42756,
            "state": "stopped_after_verification",
            "start_command": "python main.py",
        },
    )
    result = delivery.resolve_delivery(
        ["DISCUSSION_PORT=42756 .venv/Scripts/python.exe main.py"],
        str(tmp_path),
        [str(project)],
        probe=False,
    )
    access = result["access"]
    assert access["deploy_url"] == "http://127.0.0.1:42756/"
    assert access["state"] == "stopped"
    assert access["verified"] is False
    lines = "\n".join(delivery.render_delivery_lines(result))
    assert "42756" in lines
    assert "已停止" in lines
    assert "启动命令" in lines


def test_resolver_excludes_audit_preview_from_primary_url(tmp_path):
    project = tmp_path / "realtime"
    _deploy_info(
        project,
        {"url": "http://127.0.0.1:8199/", "host": "127.0.0.1", "port": 8199, "pid": 27908},
    )
    result = delivery.resolve_delivery(
        ["python server/main.py", "python -m http.server 8321 --bind 127.0.0.1"],
        str(tmp_path),
        [str(project)],
        probe=False,
    )
    access = result["access"]
    assert access["deploy_url"] == "http://127.0.0.1:8199/"
    assert "http://127.0.0.1:8321/" in access["previews"]
    assert delivery.primary_links(result) == ["http://127.0.0.1:8199/"]
    lines = "\n".join(delivery.render_delivery_lines(result))
    assert "预览" in lines and "8321" in lines


def test_resolver_without_deploy_info_only_preview_is_not_primary(tmp_path):
    result = delivery.resolve_delivery(
        ["python -m http.server 8321 --bind 127.0.0.1"], str(tmp_path), [], probe=False
    )
    access = result["access"]
    assert access["deploy_url"] == ""
    assert "http://127.0.0.1:8321/" in access["previews"]
    assert "http://127.0.0.1:8321/" in access["served_urls"]
    lines = "\n".join(delivery.render_delivery_lines(result))
    assert "访问链接" in lines and "8321" in lines
    assert "未检测到" in lines


def test_resolver_reads_runtime_json_and_manifest_access(tmp_path):
    project = tmp_path / "app"
    project.mkdir()
    (project / "runtime.json").write_text(
        json.dumps({"api_port": 8071, "url": "http://127.0.0.1:8071/"}),
        encoding="utf-8",
    )
    result = delivery.resolve_delivery([], str(tmp_path), [str(project)], probe=False)
    access = result["access"]
    assert access["deploy_url"] == "http://127.0.0.1:8071/"
    assert access["source"] == "runtime.json"


def test_session_detail_exposes_persisted_delivery(client, tmp_path):
    import asyncio

    from core.harness import harness_instance

    harness = harness_instance()
    workspace = tmp_path / "proj"
    project = workspace / "app"
    _deploy_info(project, {"url": "http://127.0.0.1:20668/", "host": "127.0.0.1", "port": 20668})
    session = asyncio.run(
        harness.manager.create_session(
            kind="dev",
            title="delivery api",
            provider="mock",
            model="mock-deterministic",
            workspace=str(workspace),
        )
    )

    async def go():
        await harness.runtime._ensure_task_summary(
            session["id"],
            "r_delivery_api",
            session,
            {
                "output_targets": [str(project)],
                "delivery_since": 0.0,
                "total_steps": 3,
                "shell_calls": ["python start_server.py"],
            },
            status="done",
            error="",
        )

    asyncio.run(go())
    detail = client.get(f"/api/sessions/{session['id']}").json()["data"]
    delivery = detail["session"]["delivery"]
    assert delivery["access"]["deploy_url"] == "http://127.0.0.1:20668/"
    assert delivery["manifest_path"]
    endpoint = client.get(f"/api/sessions/{session['id']}/delivery").json()["data"]
    assert endpoint["delivery"]["access"]["port"] == 20668
    messages = client.get(f"/api/sessions/{session['id']}/messages").json()["data"]
    assert messages[-1]["kind"] == "delivery_summary"
    assert "20668" in messages[-1]["content"]


def test_manifest_access_merges_delivery_contract():
    manifest = outcome.build_manifest(
        session_id="s1",
        run_id="r1",
        status="done",
        reason="ok",
        steps=1,
        workspace="",
        produced=[],
        missing=[],
        served_urls=["http://127.0.0.1:20668/"],
        out_of_workspace=[],
        shell_calls=[],
        access={
            "deploy_url": "http://127.0.0.1:20668/",
            "verified": True,
            "http_status": 200,
            "state": "running",
            "previews": [],
            "served_urls": ["http://127.0.0.1:20668/"],
        },
    )
    assert manifest["access"]["deploy_url"] == "http://127.0.0.1:20668/"
    assert manifest["access"]["verified"] is True
    assert manifest["access"]["served_urls"] == ["http://127.0.0.1:20668/"]
