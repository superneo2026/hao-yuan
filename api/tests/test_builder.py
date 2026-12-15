from __future__ import annotations

import json
import os
import sys
import time
import uuid


def _builder_module():
    return sys.modules.get("extensions.builders")


def _wait(client, session_id, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        session = client.get(f"/api/sessions/{session_id}").json()["data"]["session"]
        if session["status"] in ("done", "error", "cancelled", "idle"):
            return session
        time.sleep(0.1)
    return client.get(f"/api/sessions/{session_id}").json()["data"]["session"]


def test_builder_info_exposes_security_fence(client):
    payload = client.get("/api/builders/info").json()
    assert payload["code"] == 200
    data = payload["data"]
    assert data["agent"] == "builder"
    assert data["safety"]["workspace_locked"] is True
    assert data["safety"]["shell_disabled"] is True
    assert data["safety"]["plugin_auto_enable"] is False
    assert "run_shell" not in data["tools"]


def test_build_skill_locks_workspace_and_gate(client):
    name = f"ai-test-{uuid.uuid4().hex[:8]}"
    response = client.post(
        "/api/builders/skills",
        json={"requirement": "创建一个用于验证 AI 技能构建安全围栏的测试技能", "name": name, "title": "安全测试技能"},
    ).json()
    assert response["code"] == 200
    session_id = response["data"]["session_id"]
    try:
        assert client.patch(
            f"/api/sessions/{session_id}", json={"workspace": "/tmp"}
        ).json()["code"] != 200
        assert client.patch(
            f"/api/sessions/{session_id}", json={"gate_mode": "allow_all"}
        ).json()["code"] != 200
        session = _wait(client, session_id)
        meta = json.loads(session.get("meta") or "{}")
        assert meta["builder"] == "skill"
        assert meta["target"] == name
        assert meta["agent"] == "builder"
        assert session["gate_mode"] == "allow_all"
    finally:
        client.post(f"/api/sessions/{session_id}/cancel")


def test_build_plugin_creates_disabled_ai_plugin(client, tmp_path, monkeypatch):
    builder = _builder_module()
    assert builder is not None
    monkeypatch.setattr(builder, "GITIGNORE_PLUGINS_DIR", tmp_path / "gitignore_plugins")
    monkeypatch.setattr(builder, "PLUGIN_DIRS", (builder.PLUGINS_DIR, tmp_path / "gitignore_plugins"))
    name = f"ai-plugin-{uuid.uuid4().hex[:8]}"
    response = client.post(
        "/api/builders/plugins",
        json={
            "requirement": "创建一个用于验证 AI 插件构建安全围栏与默认关闭策略的测试插件",
            "name": name,
            "title": "安全测试插件",
            "source": "gitignored",
        },
    ).json()
    assert response["code"] == 200
    session_id = response["data"]["session_id"]
    target = tmp_path / "gitignore_plugins" / name
    try:
        manifest = json.loads((target / "plugin.json").read_text(encoding="utf-8"))
        assert manifest["name"] == name
        assert manifest["ai_generated"] is True
        assert manifest["default_enabled"] is False
        assert manifest["build_session"] == session_id
        assert (target / "plugin.py").is_file()
        conflict = client.post(
            "/api/builders/plugins",
            json={"requirement": "再次创建同名插件用于验证冲突保护", "name": name},
        ).json()
        assert conflict["code"] == 409
        history = client.get("/api/builders/history", params={"type": "plugin", "target": name}).json()
        assert history["code"] == 200
        assert history["data"]["builds"][0]["session_id"] == session_id
    finally:
        client.post(f"/api/sessions/{session_id}/cancel")


def test_finalize_skill_writes_into_ai_library(client):
    import asyncio

    from core.harness import harness_instance

    builder = _builder_module()
    harness = harness_instance()
    name = f"ai-final-{uuid.uuid4().hex[:8]}"
    target = builder.AI_SKILLS_DIR / f"{name}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        "---\n"
        f"name: {name}\n"
        "title: Finalize Test\n"
        "description: verifies finalize\n"
        "kinds: dev\n"
        "triggers: test, finalize\n"
        "---\n\n"
        "## Steps\n1. verify\n",
        encoding="utf-8",
    )
    session = {
        "id": f"s_final_{uuid.uuid4().hex[:8]}",
        "meta": json.dumps({"builder": "skill", "target": name}),
        "workspace": str(builder.AI_SKILLS_DIR),
    }
    try:
        ok, messages = asyncio.run(builder._finalize(harness, session))
        assert ok is True, messages
        skill = harness.skills.get(name)
        assert skill is not None
        assert skill.source == "ai"
        expected_mode = 0o666 if os.name == "nt" else 0o644
        assert target.stat().st_mode & 0o777 == expected_mode
    finally:
        target.unlink(missing_ok=True)
        harness.skills.load_all()


def test_finalize_plugin_forces_disabled_and_prunes_scripts(client, tmp_path, monkeypatch):
    import asyncio

    from core.harness import harness_instance

    builder = _builder_module()
    harness = harness_instance()
    root = tmp_path / "gitignore_plugins"
    name = f"ai-final-plugin-{uuid.uuid4().hex[:8]}"
    target = root / name
    target.mkdir(parents=True)
    (target / "plugin.json").write_text(
        json.dumps(
            {
                "name": name,
                "title": "Finalize Plugin",
                "version": "0.1.0",
                "default_enabled": True,
                "backend": "plugin.py",
            }
        ),
        encoding="utf-8",
    )
    (target / "plugin.py").write_text("def register(ctx):\n    pass\n", encoding="utf-8")
    (target / "install.sh").write_text("echo unsafe\n", encoding="utf-8")
    monkeypatch.setattr(builder, "GITIGNORE_PLUGINS_DIR", root)
    monkeypatch.setattr(builder, "PLUGIN_DIRS", (builder.PLUGINS_DIR, root))
    monkeypatch.setattr(harness.plugins, "discover", lambda: None)
    session = {
        "id": f"s_final_{uuid.uuid4().hex[:8]}",
        "meta": json.dumps({"builder": "plugin", "target": name, "source": "gitignored"}),
        "workspace": str(target),
    }
    ok, messages = asyncio.run(builder._finalize(harness, session))
    assert ok is True, messages
    manifest = json.loads((target / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["ai_generated"] is True
    assert manifest["default_enabled"] is False
    assert manifest["build_session"] == session["id"]
    assert not (target / "install.sh").exists()


def test_legacy_plugin_specs_are_coerced_to_host_contracts():
    from dataclasses import dataclass

    from core.plugin import _coerce_agent_spec, _coerce_tool_spec

    @dataclass
    class LegacyToolSpec:
        name: str
        description: str = ""
        parameters: dict | None = None
        tags: tuple = ()

    @dataclass
    class LegacyAgentSpec:
        name: str
        description: str = ""
        instructions: str = ""
        tools: tuple = ()
        tags: tuple = ()

    tool = _coerce_tool_spec(
        LegacyToolSpec(
            name="demo_tool",
            description="demo",
            parameters={"type": "object", "properties": {"x": {"type": "string"}}},
        )
    )
    assert tool.name == "demo_tool"
    assert tool.input_schema["properties"]["x"]["type"] == "string"

    agent = _coerce_agent_spec(
        LegacyAgentSpec(name="demo_agent", instructions="be useful", tools=("demo_tool",))
    )
    assert agent.title == "demo_agent"
    assert agent.tools == ["demo_tool"]
    assert agent.model_dump()["name"] == "demo_agent"
