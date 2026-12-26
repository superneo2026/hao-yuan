from __future__ import annotations

import asyncio
import sys
from pathlib import Path

PLUGINS = Path(__file__).resolve().parents[1] / "plugins"


def test_four_evolution_layer_plugins_loaded(client):
    data = client.get("/api/plugins").json()["data"]
    by_name = {item["name"]: item for item in data}
    for name in ("evolution-asset", "evolution-policy", "evolution-architecture", "evolution-model"):
        assert name in by_name, name
        assert by_name[name]["enabled"] is True, name
        assert by_name[name]["loaded"] is True, name
        assert not by_name[name]["error"], by_name[name]["error"]


def test_policy_layer_learns_and_exposes_hints(client):
    client.post("/api/evolution-policy/reset", json={})
    policy_dir = str(PLUGINS / "evolution-policy")
    if policy_dir not in sys.path:
        sys.path.insert(0, policy_dir)
    import evo_policy_core  # type: ignore

    service = evo_policy_core.get_service()
    service.active = True
    client.put("/api/evolution-policy/settings", json={"min_samples": 3, "auto_hints": True})

    async def feed():
        await service.on_event("sess-policy-1", "route", {"task_type": "feature", "kind": "dev"})
        for _ in range(3):
            await service.on_event("sess-policy-1", "tool.end", {"tool": "run_shell", "ok": False, "ms": 120})

    asyncio.run(feed())
    hints = service.hints_for("feature")
    assert hints and any("run_shell" in hint for hint in hints)
    context = service.prompt_context({"id": "sess-policy-1"}, "dev", "feature", False)
    assert "Learned policy hints" in context
    overview = client.get("/api/evolution-policy/overview").json()["data"]
    assert overview["counts"]["tools"] >= 1
    client.post("/api/evolution-policy/reset", json={})


def test_architecture_layer_profiles_switch_and_rollback(client):
    overview = client.get("/api/evolution-architecture/overview").json()["data"]
    names = {item["name"] for item in overview["profiles"]}
    assert {"balanced", "plan-first", "verify-first", "lite-fast"} <= names

    switched = client.put("/api/evolution-architecture/settings", json={"active_profile": "plan-first"}).json()["data"]
    assert switched["active_profile"] == "plan-first"
    context = client.put("/api/evolution-architecture/settings", json={})
    assert context.status_code == 200

    archived_dir = str(PLUGINS / "evolution-architecture")
    if archived_dir not in sys.path:
        sys.path.insert(0, archived_dir)
    import evo_architecture_core  # type: ignore

    service = evo_architecture_core.get_service()
    service.active = True
    prompt = service.prompt_context({"id": "s-arch"}, "dev", "feature", False)
    assert "plan-first" in prompt

    rolled = client.post("/api/evolution-architecture/rollback", json={}).json()["data"]
    assert rolled["active_profile"] == "balanced"
    client.put("/api/evolution-architecture/settings", json={"active_profile": "balanced"})


def test_model_layer_demo_chain(client):
    overview = client.get("/api/evolution-model/overview").json()["data"]
    assert overview["stage"] == "demo_pending"
    assert "待优化上线" in overview["pending_note"]
    settings = client.put(
        "/api/evolution-model/settings",
        json={"base_model": "Qwen3.5-2B", "local_endpoint": "http://127.0.0.1:11434"},
    ).json()["data"]
    assert settings["base_model"] == "Qwen3.5-2B"
    exported = client.post("/api/evolution-model/export", json={}).json()["data"]
    assert exported["format"] == "jsonl"
    assert exported["path"].endswith(".jsonl")
    trained = client.post("/api/evolution-model/train", json={}).json()
    assert trained["code"] == 200
    assert trained["data"]["status"] == "pending_optimization"
    client.post("/api/evolution-model/clear", json={})


def test_layer_plugin_can_be_toggled_off_and_on(client):
    off = client.post("/api/plugins/evolution-model/toggle", json={"enabled": False}).json()["data"]
    assert off["enabled"] is False
    by_name = {item["name"]: item for item in client.get("/api/plugins").json()["data"]}
    assert by_name["evolution-model"]["loaded"] is False
    missing = client.get("/api/evolution-model/overview")
    assert missing.status_code == 404

    on = client.post("/api/plugins/evolution-model/toggle", json={"enabled": True}).json()["data"]
    assert on["enabled"] is True
    assert on["loaded"] is True
    restored = client.get("/api/evolution-model/overview")
    assert restored.status_code == 200
    assert restored.json()["code"] == 200
