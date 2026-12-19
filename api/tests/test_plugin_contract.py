from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.harness import Harness
from core.plugin import PluginContext, PluginManager
from core.plugin_contract import PluginManifestError, validate_manifest


def test_validate_manifest_normalizes_and_checks_contract(tmp_path):
    manifest = {
        "name": "demo",
        "title": "Demo",
        "version": "1.0.0",
        "api_version": 1,
        "permissions": ["routers", "hooks"],
        "system_deps": ["guacd"],
        "backend": "plugin.py",
        "frontend": {"token_delivery": "postmessage", "nav": [{"label": "Demo", "path": "/plugin/demo"}]},
    }
    result = validate_manifest(manifest, tmp_path, "tracked")
    assert result["name"] == "demo"
    assert result["api_version"] == 1
    assert result["permissions"] == ["hooks", "routers"]
    assert result["system_deps"] == ["guacd"]
    assert result["frontend"]["token_delivery"] == "postmessage"
    assert result["_dir"] == str(tmp_path.resolve())


@pytest.mark.parametrize(
    "manifest",
    [
        {"name": "demo", "title": "Demo", "version": "1.0.0", "api_version": 999},
        {"name": "demo", "title": "Demo", "version": "1.0.0", "permissions": ["root"]},
        {"name": "demo", "title": "Demo", "version": "1.0.0", "backend": "../escape.py"},
        {"name": "../demo", "title": "Demo", "version": "1.0.0"},
        {"name": "demo", "title": "Demo", "version": "1.0.0", "frontend": {"token_delivery": "cookie"}},
    ],
)
def test_validate_manifest_rejects_invalid_contract(tmp_path, manifest):
    with pytest.raises(PluginManifestError):
        validate_manifest(manifest, tmp_path, "tracked")


def test_plugin_context_close_removes_hooks(tmp_path):
    hooks = {}
    context = PluginContext(
        harness=SimpleNamespace(plugin_hooks=hooks),
        manifest={"name": "demo", "permissions": ["hooks"]},
        plugin_dir=tmp_path,
    )

    def first():
        return 1

    def second():
        return 2

    context.on("session.finished", first)
    context.on("session.finished", second)
    assert hooks["session.finished"] == [first, second]

    context.close()
    assert hooks["session.finished"] == []


class _Registry:
    def __init__(self):
        self.removed = []

    def unregister_source(self, name):
        self.removed.append(name)


class _Skills:
    def remove_source(self, name):
        return None


class _FakeHarness:
    def __init__(self):
        self.plugin_routers = []
        self.plugin_middlewares = []
        self.plugin_hooks = {}
        self.tools = _Registry()
        self.agents = _Registry()
        self.skills = _Skills()


def _write_plugin(root: Path, name: str, permissions: list[str], body: str) -> None:
    directory = root / name
    directory.mkdir(parents=True)
    (directory / "plugin.json").write_text(
        json.dumps(
            {
                "name": name,
                "title": name,
                "version": "1.0.0",
                "api_version": 1,
                "permissions": permissions,
            }
        ),
        encoding="utf-8",
    )
    (directory / "plugin.py").write_text(body, encoding="utf-8")


def test_plugin_reload_does_not_duplicate_hooks(tmp_path):
    plugins_dir = tmp_path / "plugins"
    _write_plugin(
        plugins_dir,
        "hook-demo",
        ["hooks"],
        "def register(ctx):\n    ctx.on('demo', lambda: None)\n",
    )
    harness = _FakeHarness()
    manager = PluginManager(harness, plugins_dir, tmp_path / "state.db")
    manager.discover()
    manager.load()
    assert len(manager.harness.plugin_hooks["demo"]) == 1

    async def cycle():
        await manager.unload_one("hook-demo")
        assert manager.harness.plugin_hooks["demo"] == []
        assert await manager.load_one("hook-demo") is True

    asyncio.run(cycle())
    assert len(harness.plugin_hooks["demo"]) == 1


def test_plugin_permissions_block_undeclared_capabilities(tmp_path):
    harness = _FakeHarness()
    context = PluginContext(
        harness=harness,
        manifest={"name": "demo", "permissions": ["routers"]},
        plugin_dir=tmp_path,
    )
    assert context.allows("routers") is True
    assert context.allows("hooks") is False
    with pytest.raises(PermissionError):
        context.on("demo", lambda: None)


def test_route_conflicts_are_rejected(tmp_path):
    existing = SimpleNamespace(path="/api/demo", methods={"GET"})
    duplicate = SimpleNamespace(path="/api/demo", methods={"GET"})
    fresh = SimpleNamespace(path="/api/demo/new", methods={"GET"})
    app = SimpleNamespace(router=SimpleNamespace(routes=[existing]))

    harness = Harness.__new__(Harness)
    harness.app = app
    harness._route_lock = threading.RLock()
    harness.plugins = SimpleNamespace(errors={})
    harness.mount_plugin_routers(
        [SimpleNamespace(routes=[duplicate, fresh])],
        "demo",
    )

    paths = [route.path for route in app.router.routes]
    assert paths == ["/api/demo", "/api/demo/new"]
    assert harness.plugins.errors["demo"] == "route conflict: /api/demo"


def test_discover_records_invalid_manifest(tmp_path):
    plugins_dir = tmp_path / "plugins"
    directory = plugins_dir / "broken"
    directory.mkdir(parents=True)
    (directory / "plugin.json").write_text(
        json.dumps({"name": "broken", "title": "", "version": "1.0.0"}),
        encoding="utf-8",
    )
    manager = PluginManager(_FakeHarness(), plugins_dir, tmp_path / "state.db")
    manager.discover()
    assert "broken" in manager.errors
    assert manager.status() == []


def test_plugin_contract_endpoint(client):
    data = client.get("/api/plugins/contract").json()["data"]
    assert data["api_version"] >= 1
    assert data["bridge_version"] == 1
    assert "postmessage" in data["token_delivery"]


def test_contributions_are_versioned_and_carry_token_delivery(client):
    data = client.get("/api/plugins/contributions").json()["data"]
    assert data["api_version"] >= 1
    assert data["nav"]
    assert all(item.get("token_delivery") in {"query", "postmessage"} for item in data["nav"])
    workbench = next(item for item in data["nav"] if item["plugin"] == "coding")
    assert workbench["token_delivery"] == "query"


def test_failed_load_rolls_back_hooks_and_routers(tmp_path):
    plugins_dir = tmp_path / "plugins"
    _write_plugin(
        plugins_dir,
        "broken-demo",
        ["hooks", "routers"],
        "from fastapi import APIRouter\n"
        "def register(ctx):\n"
        "    ctx.on('demo', lambda: None)\n"
        "    ctx.add_router(APIRouter())\n"
        "    raise RuntimeError('boom')\n",
    )
    harness = _FakeHarness()
    manager = PluginManager(harness, plugins_dir, tmp_path / "state.db")
    manager.discover()
    manager.load()
    assert manager.loaded["broken-demo"] is False
    assert harness.plugin_routers == []
    assert harness.plugin_hooks.get("demo", []) == []
    assert "RuntimeError" in manager.status()[0]["error"]


def test_middleware_dispatcher_tracks_enabled_specs():
    from core.plugin_middleware import PluginMiddlewareDispatcher

    events = []

    class Recorder:
        def __init__(self, app, tag):
            self.app = app
            self.tag = tag

        async def __call__(self, scope, receive, send):
            events.append(self.tag)
            await self.app(scope, receive, send)

    async def endpoint(scope, receive, send):
        events.append("endpoint")

    specs = [("alpha", Recorder, {"tag": "alpha"}), ("beta", Recorder, {"tag": "beta"})]
    state = {"alpha": True, "beta": False}
    dispatcher = PluginMiddlewareDispatcher(
        endpoint,
        lambda: specs,
        lambda name: state.get(name, False),
    )

    asyncio.run(dispatcher({"type": "http"}, None, None))
    assert events == ["alpha", "endpoint"]

    events.clear()
    state["beta"] = True
    asyncio.run(dispatcher({"type": "http"}, None, None))
    assert events == ["beta", "alpha", "endpoint"]

    events.clear()
    specs.pop(0)
    asyncio.run(dispatcher({"type": "http"}, None, None))
    assert events == ["beta", "endpoint"]


def test_package_integrity_matches_tree_hash(tmp_path, monkeypatch):
    from extensions import marketplace

    monkeypatch.setattr(marketplace, "PLUGINS_DIR", tmp_path / "plugins")
    monkeypatch.setattr(marketplace, "GITIGNORE_PLUGINS_DIR", tmp_path / "gitignore_plugins")
    source = tmp_path / "source"
    source.mkdir()
    manifest = {"name": "digest-demo", "title": "Digest", "version": "1.0.0"}
    (source / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    (source / "plugin.py").write_text("def register(ctx):\n    pass\n", encoding="utf-8")
    expected = marketplace._tree_sha256(source)
    data = _zip_root(source, "digest-demo")
    result = marketplace._extract_package(data, expected_sha256=expected)
    assert result["name"] == "digest-demo"


def test_package_integrity_rejects_mismatch(tmp_path, monkeypatch):
    from extensions import marketplace

    monkeypatch.setattr(marketplace, "PLUGINS_DIR", tmp_path / "plugins")
    monkeypatch.setattr(marketplace, "GITIGNORE_PLUGINS_DIR", tmp_path / "gitignore_plugins")
    source = tmp_path / "source"
    source.mkdir()
    (source / "plugin.json").write_text(
        json.dumps({"name": "digest-demo", "title": "Digest", "version": "1.0.0"}),
        encoding="utf-8",
    )
    (source / "plugin.py").write_text("def register(ctx):\n    pass\n", encoding="utf-8")
    data = _zip_root(source, "digest-demo")
    with pytest.raises(ValueError, match="完整性"):
        marketplace._extract_package(data, expected_sha256="0" * 64)


def _zip_root(source: Path, prefix: str) -> bytes:
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                archive.write(path, f"{prefix}/{path.relative_to(source).as_posix()}")
    return buffer.getvalue()
