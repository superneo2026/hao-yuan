from __future__ import annotations

import importlib.util
import json
import os
import sys
import time
from pathlib import Path

from harness import deliverable

API_DIR = Path(__file__).resolve().parent.parent
PLUGINS = API_DIR / "plugins"


def test_main_document_prefers_index_html_over_newer_readme(tmp_path):
    dist = tmp_path / "web" / "dist"
    dist.mkdir(parents=True)
    index = dist / "index.html"
    readme = tmp_path / "README.md"
    index.write_text("<html><body>app</body></html>", encoding="utf-8")
    readme.write_text("# readme\n" + "说明文字" * 100, encoding="utf-8")
    old = time.time() - 60
    os.utime(index, (old, old))
    chosen = deliverable.main_document([str(readme), str(index)])
    assert chosen and chosen[0].endswith("index.html")


def test_main_document_falls_back_to_markdown_when_no_html(tmp_path):
    readme = tmp_path / "README.md"
    readme.write_text("# doc\ncontent", encoding="utf-8")
    chosen = deliverable.main_document([str(readme)])
    assert chosen == [str(readme)]


def test_coding_agent_exposes_delivery_kit_tools():
    from core.contracts import AgentSpec
    from plugins.coding import plugin as coding_plugin

    class _Tools:
        def __getattr__(self, name):
            return lambda *args, **kwargs: None

    class _Ctx:
        name = "coding"

        def __init__(self):
            self.tools = _Tools()
            self.agents: list[AgentSpec] = []

        def add_skill_dir(self, *args, **kwargs):
            return None

        def register_agent(self, spec):
            self.agents.append(spec)

    ctx = _Ctx()
    coding_plugin.register(ctx)
    coding = next(agent for agent in ctx.agents if agent.name == "coding")
    for kit_tool in ("web_delivery_kit", "community_kit", "realtime_voice_kit"):
        assert kit_tool in coding.tools


def test_community_kit_accepts_slug_in_category_id_field(tmp_path):
    source = PLUGINS / "community-kit" / "templates" / "backend" / "app.py"
    spec = importlib.util.spec_from_file_location("haoyuan_community_kit_catid_app", source)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    from fastapi.testclient import TestClient

    client = TestClient(module.create_app(str(tmp_path / "community.db"), "test-secret"))
    assert client.post("/api/auth/register", json={"username": "carol", "password": "secret1"}).status_code == 200
    token = client.post("/api/auth/login", json={"username": "carol", "password": "secret1"}).json()["data"]["token"]
    headers = {"Authorization": f"Bearer {token}"}
    created = client.post(
        "/api/posts",
        json={
            "title": "评测帖子",
            "content": "内容",
            "category_id": "general",
            "category_slug": "general",
            "tags": ["评测", "豪源"],
        },
        headers=headers,
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["code"] == 200 and body["data"]["id"]


def test_kit_contracts_and_web_selftest_template_present():
    web_self = PLUGINS / "web-delivery" / "templates" / "tests" / "selftest.py"
    assert web_self.is_file()
    contract = (PLUGINS / "realtime-voice" / "templates" / "API_CONTRACT.md").read_text(encoding="utf-8")
    assert "SenseVoiceSmall" in contract and "model.onnx" in contract
    assert "/assets/*" in contract and "immutable" in contract
    assert "404" in contract
    web_skill = (PLUGINS / "web-delivery" / "skills" / "web-delivery-kit.md").read_text(encoding="utf-8")
    assert "tests/selftest.py" in web_skill
    community_skill = (PLUGINS / "community-kit" / "skills" / "fullstack-community-kit.md").read_text(encoding="utf-8")
    assert "requirements.txt" in community_skill and "404" in community_skill
    realtime_skill = (PLUGINS / "realtime-voice" / "skills" / "realtime-voice-kit.md").read_text(encoding="utf-8")
    assert "models/SenseVoiceSmall/" in realtime_skill and "requirements.txt" in realtime_skill
    assert "base: '/'" in realtime_skill and "Content-Encoding" in realtime_skill
    vue_skill = (PLUGINS / "coding" / "skills" / "web-app-vue.md").read_text(encoding="utf-8")
    assert "base: '/'" in vue_skill and "immutable" in vue_skill
