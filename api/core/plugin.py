from __future__ import annotations

import asyncio
import importlib.util
import json
import sqlite3
import sys
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from core.plugin_contract import PluginPaths, plugin_paths, validate_manifest


def _attr(obj: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if isinstance(obj, dict) and name in obj:
            return obj[name]
        if hasattr(obj, name):
            return getattr(obj, name)
    return default


def _tool_spec_compat(
    name: str = "",
    description: str = "",
    input_schema: Any = None,
    parameters: Any = None,
    tags: Any = None,
    risk: str = "low",
    side_effect: str = "none",
    timeout_s: float = 30,
    readonly: Any = None,
    read_only: Any = None,
    confirm: bool = False,
    subagent: bool = False,
    **_kwargs: Any,
):
    """Permissive constructor used by ctx.ToolSpec for third-party/AI plugins."""
    from core.contracts import ToolSpec

    schema = input_schema if isinstance(input_schema, dict) else parameters
    if not isinstance(schema, dict):
        schema = {"type": "object", "properties": {}}
    if readonly is None:
        readonly = read_only
    return ToolSpec(
        name=str(name or ""),
        description=str(description or ""),
        input_schema=schema,
        risk=risk or "low",
        side_effect=side_effect or "none",
        timeout_s=float(timeout_s or 30),
        readonly=True if readonly is None else bool(readonly),
        confirm=bool(confirm),
        subagent=bool(subagent),
    )


def _agent_spec_compat(
    name: str = "",
    title: str = "",
    description: str = "",
    instructions: str = "",
    system_prompt: str = "",
    tools: Any = None,
    kind: str = "general",
    auto_skills: Any = True,
    tags: Any = None,
    **_kwargs: Any,
):
    """Permissive constructor used by ctx.AgentSpec for third-party/AI plugins."""
    from core.contracts import AgentSpec

    name = str(name or "")
    return AgentSpec(
        name=name,
        title=str(title or name),
        description=str(description or ""),
        instructions=str(instructions or system_prompt or ""),
        tools=[str(item) for item in (tools or [])],
        auto_skills=bool(auto_skills),
        kind=str(kind or "general"),
    )


def _coerce_tool_spec(spec: Any):
    from core.contracts import ToolSpec

    if isinstance(spec, ToolSpec):
        return spec
    schema = _attr(spec, "input_schema", "parameters", default=None)
    if not isinstance(schema, dict):
        schema = {"type": "object", "properties": {}}
    return ToolSpec(
        name=str(_attr(spec, "name", default="") or ""),
        description=str(_attr(spec, "description", default="") or ""),
        input_schema=schema,
        risk=_attr(spec, "risk", default="low") or "low",
        side_effect=_attr(spec, "side_effect", default="none") or "none",
        timeout_s=float(_attr(spec, "timeout_s", default=30) or 30),
        readonly=bool(_attr(spec, "readonly", "read_only", default=True)),
        confirm=bool(_attr(spec, "confirm", default=False)),
        subagent=bool(_attr(spec, "subagent", default=False)),
    )


def _coerce_agent_spec(spec: Any):
    from core.contracts import AgentSpec

    if isinstance(spec, AgentSpec):
        return spec
    name = str(_attr(spec, "name", default="") or "")
    return AgentSpec(
        name=name,
        title=str(_attr(spec, "title", default="") or name),
        description=str(_attr(spec, "description", default="") or ""),
        instructions=str(_attr(spec, "instructions", "system_prompt", default="") or ""),
        tools=[str(item) for item in (_attr(spec, "tools", default=[]) or [])],
        auto_skills=bool(_attr(spec, "auto_skills", default=True)),
        kind=str(_attr(spec, "kind", default="dev") or "dev"),
    )


class PluginLogger:
    def __init__(self, name: str):
        self.name = name

    def _emit(self, level: str, message: str) -> None:
        print(f"[plugin:{self.name}] {level}: {message}")

    def debug(self, message: str) -> None:
        self._emit("debug", message)

    def info(self, message: str) -> None:
        self._emit("info", message)

    def warning(self, message: str) -> None:
        self._emit("warning", message)

    def error(self, message: str) -> None:
        self._emit("error", message)


@dataclass
class PluginContext:
    harness: Any
    manifest: dict[str, Any]
    plugin_dir: Path
    config: dict[str, Any] = field(default_factory=dict)
    _hooks: list[tuple[str, Callable]] = field(default_factory=list, repr=False)
    _tasks: set[Any] = field(default_factory=set, repr=False)
    _middlewares: list[tuple[str, Any, dict[str, Any]]] = field(default_factory=list, repr=False)
    _paths: PluginPaths | None = field(default=None, repr=False)
    _logger: PluginLogger | None = field(default=None, repr=False)
    _closed: bool = field(default=False, repr=False)

    @property
    def name(self) -> str:
        return self.manifest["name"]

    @property
    def api_version(self) -> int:
        return int(self.manifest.get("api_version", 1))

    @property
    def api_prefix(self) -> str:
        from plugin_api import API_PREFIX

        return API_PREFIX

    @property
    def host_version(self) -> str:
        from configs.configs import APP_VERSION

        return APP_VERSION

    @property
    def permissions(self) -> frozenset[str]:
        declared = self.manifest.get("permissions")
        return frozenset(declared) if isinstance(declared, list) else frozenset()

    @property
    def paths(self) -> PluginPaths:
        if self._paths is None:
            self._paths = plugin_paths(self.name)
        return self._paths

    @property
    def data_dir(self) -> Path:
        return self.paths.data_dir

    @property
    def logger(self) -> PluginLogger:
        if self._logger is None:
            self._logger = PluginLogger(self.name)
        return self._logger

    def allows(self, permission: str) -> bool:
        declared = self.manifest.get("permissions")
        return declared is None or permission in set(declared)

    def _require(self, permission: str) -> None:
        if not self.allows(permission):
            raise PermissionError(f"plugin {self.name} is not allowed to use {permission}")

    @property
    def tools(self):
        self._require("tools")
        return self.harness.tools

    @property
    def agents(self):
        self._require("agents")
        return self.harness.agents

    @property
    def storage(self):
        self._require("storage")
        return self.harness.storage

    @property
    def events(self):
        self._require("events")
        return self.harness.events

    @property
    def ToolSpec(self):
        """宿主契约构造器：插件应优先使用 ctx.ToolSpec，兼容 AI 生成的旧写法。"""
        return _tool_spec_compat

    @property
    def AgentSpec(self):
        """宿主契约构造器：插件应优先使用 ctx.AgentSpec，兼容 AI 生成的旧写法。"""
        return _agent_spec_compat

    def register_tool(self, spec, handler) -> None:
        self._require("tools")
        spec = _coerce_tool_spec(spec)
        spec.source = self.name
        self.harness.tools.register(spec, handler)

    def register_agent(self, spec) -> None:
        self._require("agents")
        spec = _coerce_agent_spec(spec)
        spec.source = self.name
        self.harness.agents.register(spec)

    def add_skill_dir(self, relative: str = "skills") -> None:
        self._require("skills")
        directory = self.plugin_dir / relative
        if directory.is_dir():
            self.harness.skills.add_dir(directory, self.name)

    def add_router(self, router) -> None:
        self._require("routers")
        if router is not None:
            self.harness.plugin_routers.append(router)

    def add_middleware(self, middleware, **kwargs) -> None:
        self._require("middleware")
        if middleware is not None:
            spec = (self.name, middleware, kwargs)
            self._middlewares.append(spec)
            self.harness.plugin_middlewares.append(spec)

    def on(self, hook: str, callback: Callable):
        self._require("hooks")
        self.harness.plugin_hooks.setdefault(hook, []).append(callback)
        entry = (hook, callback)
        self._hooks.append(entry)

        def unsubscribe() -> None:
            try:
                self.harness.plugin_hooks.get(hook, []).remove(callback)
            except ValueError:
                pass
            if entry in self._hooks:
                self._hooks.remove(entry)

        return unsubscribe

    def create_task(self, coro):
        task = asyncio.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for hook, callback in list(self._hooks):
            try:
                self.harness.plugin_hooks.get(hook, []).remove(callback)
            except ValueError:
                pass
        self._hooks.clear()
        for spec in list(self._middlewares):
            try:
                self.harness.plugin_middlewares.remove(spec)
            except ValueError:
                pass
        self._middlewares.clear()
        for task in list(self._tasks):
            task.cancel()
        self._tasks.clear()

    def log(self, message: str) -> None:
        self.logger.info(message)

class PluginManager:
    def __init__(
        self,
        harness: Any,
        plugins_dir: Path,
        db_path: Path,
        extra_dirs: tuple[Path, ...] = (),
        connector_dirs: tuple[Path, ...] = (),
    ):
        self.harness = harness
        self.plugins_dir = Path(plugins_dir)
        self.connector_dirs = tuple(Path(directory) for directory in connector_dirs)
        self.plugin_dirs = (
            self.plugins_dir,
            *self.connector_dirs,
            *(Path(directory) for directory in extra_dirs),
        )
        self.db_path = Path(db_path)
        self.manifests: dict[str, dict[str, Any]] = {}
        self.sources: dict[str, str] = {}
        self.contexts: dict[str, PluginContext] = {}
        self.loaded: dict[str, bool] = {}
        self.errors: dict[str, str] = {}
        self.enabled: dict[str, bool] = {}
        self.routers: dict[str, list[Any]] = {}

    def _read_states(self) -> dict[str, dict[str, Any]]:
        if not self.db_path.exists():
            return {}
        try:
            connection = sqlite3.connect(str(self.db_path))
            connection.row_factory = sqlite3.Row
            rows = connection.execute("SELECT name, enabled, config FROM plugins").fetchall()
            connection.close()
            return {row["name"]: {"enabled": bool(row["enabled"]), "config": json.loads(row["config"] or "{}")} for row in rows}
        except Exception:
            return {}

    def discover(self) -> list[dict[str, Any]]:
        states = self._read_states()
        found: dict[str, dict[str, Any]] = {}
        invalid: set[str] = set()
        connector_roots = {directory.resolve() for directory in self.connector_dirs}
        for directory in self.plugin_dirs:
            if not directory.exists():
                continue
            resolved = directory.resolve()
            if resolved == self.plugins_dir.resolve():
                source = "tracked"
            elif resolved in connector_roots:
                source = "connector"
            else:
                source = "gitignored"
            for manifest_path in sorted(directory.glob("*/plugin.json")):
                try:
                    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
                    manifest = validate_manifest(raw, manifest_path.parent, source)
                except Exception as exc:
                    key = manifest_path.parent.name
                    invalid.add(key)
                    self.errors[key] = f"manifest: {type(exc).__name__}: {exc}"
                    print(f"[plugin] invalid manifest {manifest_path}: {exc}")
                    continue
                name = manifest["name"]
                if name in found:
                    previous = str(found[name].get("_source") or "")
                    # A connector installed from the market intentionally shadows the
                    # bundled baseline with the same name; skip silently.
                    if previous == "connector" and source == "connector":
                        continue
                    self.errors[name] = f"duplicate plugin name: {manifest_path.parent}"
                    continue
                found[name] = manifest
        for name in list(self.manifests):
            if name in found:
                continue
            if self.loaded.get(name):
                self.errors[name] = "plugin directory missing or invalid; restart required"
                continue
            self.manifests.pop(name, None)
            self.sources.pop(name, None)
            self.enabled.pop(name, None)
            self.loaded.pop(name, None)
            self.contexts.pop(name, None)
            self.routers.pop(name, None)
            if name not in invalid:
                self.errors.pop(name, None)
        for name, manifest in found.items():
            if name in self.manifests and self.loaded.get(name):
                continue
            self.manifests[name] = manifest
            self.sources[name] = str(manifest.get("_source") or "tracked")
            state = states.get(name)
            if state is not None:
                self.enabled[name] = state["enabled"]
            elif manifest.get("ai_generated"):
                self.enabled[name] = False
            else:
                self.enabled[name] = bool(manifest.get("default_enabled", True))
            self.errors.pop(name, None)
        return list(self.manifests.values())

    def _ordered(self) -> list[dict[str, Any]]:
        remaining = {name: manifest for name, manifest in self.manifests.items() if self.enabled.get(name, True)}
        ordered: list[dict[str, Any]] = []
        loaded_names: set[str] = set()
        while remaining:
            progressed = False
            for name, manifest in list(remaining.items()):
                requires = [r for r in manifest.get("requires", []) if r in self.manifests]
                if all(required in loaded_names or not self.enabled.get(required, True) for required in requires):
                    ordered.append(manifest)
                    loaded_names.add(name)
                    remaining.pop(name, None)
                    progressed = True
            if not progressed:
                for manifest in remaining.values():
                    self.errors[manifest["name"]] = "unresolved plugin dependency cycle"
                    self.loaded[manifest["name"]] = False
                break
        return ordered

    @staticmethod
    def _load_module(module_name: str, path: Path):
        spec = importlib.util.spec_from_file_location(module_name, path)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        return module

    def _unregister_sources(self, name: str) -> None:
        self.harness.tools.unregister_source(name)
        self.harness.agents.unregister_source(name)
        remove = getattr(self.harness.skills, "remove_source", None)
        if callable(remove):
            remove(name)

    def _load_manifest(self, manifest: dict[str, Any], states: dict[str, dict[str, Any]]) -> None:
        name = manifest["name"]
        directory = Path(manifest["_dir"])
        config = (states.get(name) or {}).get("config", {}) or manifest.get("config", {})
        context = PluginContext(
            harness=self.harness,
            manifest=manifest,
            plugin_dir=directory,
            config=config,
        )
        self.contexts[name] = context
        before = len(self.harness.plugin_routers)
        try:
            backend = manifest.get("backend") or "plugin.py"
            backend_path = directory / backend
            if backend_path.is_file():
                module = self._load_module(f"haoyuan_plugin_{name}", backend_path)
                register = getattr(module, "register", None)
                if callable(register):
                    register(context)
            routes = manifest.get("routes")
            if routes:
                routes_path = directory / routes
                if routes_path.is_file():
                    module = self._load_module(f"haoyuan_plugin_{name}_routes", routes_path)
                    route_register = getattr(module, "register", None)
                    if callable(route_register):
                        route_register(context)
                    else:
                        router = getattr(module, "router", None)
                        context.add_router(router)
            self.routers[name] = self.harness.plugin_routers[before:]
            self.loaded[name] = True
            self.errors.pop(name, None)
        except Exception as exc:
            context.close()
            del self.harness.plugin_routers[before:]
            self.contexts.pop(name, None)
            self.routers[name] = []
            self.loaded[name] = False
            self.errors[name] = f"{type(exc).__name__}: {exc}"
            self._unregister_sources(name)
            print(f"[plugin:{name}] load failed: {exc}")
            traceback.print_exc()

    def load(self) -> None:
        states = self._read_states()
        for manifest in self._ordered():
            name = manifest["name"]
            if not self.enabled.get(name, True):
                self.loaded[name] = False
                continue
            self._load_manifest(manifest, states)
        # 安装全局中间件的插件（例如账号访问门禁）即使被关闭也必须加载，
        # 否则它的路由与中间件不会注册；是否真正生效由插件自己的状态决定。
        for name, manifest in self.manifests.items():
            if manifest.get("always_load") and not self.loaded.get(name):
                self._load_manifest(manifest, states)

    async def _run_startup(self, name: str) -> None:
        context = self.contexts.get(name)
        if context is None:
            return
        module = sys.modules.get(f"haoyuan_plugin_{name}")
        hook = getattr(module, "startup", None) if module else None
        if callable(hook):
            try:
                await hook(context)
            except Exception as exc:
                self.errors[name] = f"startup: {type(exc).__name__}: {exc}"

    async def load_one(self, name: str) -> bool:
        manifest = self.manifests.get(name)
        if manifest is None:
            return False
        if self.loaded.get(name) and name in self.contexts:
            return True
        self._load_manifest(manifest, self._read_states())
        if not self.loaded.get(name):
            return False
        await self._run_startup(name)
        return True

    async def unload_one(self, name: str) -> None:
        context = self.contexts.get(name)
        module = sys.modules.get(f"haoyuan_plugin_{name}")
        hook = getattr(module, "shutdown", None) if module else None
        if callable(hook) and context is not None:
            try:
                await hook(context)
            except Exception:
                pass
        if context is not None:
            context.close()
        self._unregister_sources(name)
        for module_name in (f"haoyuan_plugin_{name}", f"haoyuan_plugin_{name}_routes"):
            sys.modules.pop(module_name, None)
        self.contexts.pop(name, None)
        self.loaded[name] = False

    def routers_for(self, name: str) -> list[Any]:
        return list(self.routers.get(name, []))

    async def startup(self) -> None:
        for name, context in self.contexts.items():
            if not self.loaded.get(name):
                continue
            module = sys.modules.get(f"haoyuan_plugin_{name}")
            hook = getattr(module, "startup", None) if module else None
            if callable(hook):
                try:
                    await hook(context)
                except Exception as exc:
                    self.errors[name] = f"startup: {type(exc).__name__}: {exc}"

    async def shutdown(self) -> None:
        for name, context in self.contexts.items():
            module = sys.modules.get(f"haoyuan_plugin_{name}")
            hook = getattr(module, "shutdown", None) if module else None
            if callable(hook):
                try:
                    await hook(context)
                except Exception:
                    pass
            context.close()

    def status(self) -> list[dict[str, Any]]:
        out = []
        for name, manifest in sorted(self.manifests.items()):
            out.append(
                {
                    "name": name,
                    "title": manifest.get("title", name),
                    "version": manifest.get("version", "1.0.0"),
                    "api_version": int(manifest.get("api_version", 1)),
                    "description": manifest.get("description", ""),
                    "author": manifest.get("author", ""),
                    "requires": manifest.get("requires", []),
                    "system_deps": manifest.get("system_deps", []),
                    "permissions": manifest.get("permissions"),
                    "default_enabled": bool(manifest.get("default_enabled", True)),
                    "enabled": self.enabled.get(name, False),
                    "loaded": self.loaded.get(name, False),
                    "error": self.errors.get(name, ""),
                    "contributes": manifest.get("contributes", {}),
                    "frontend": manifest.get("frontend", {}),
                    "source": manifest.get("_source", self.sources.get(name, "tracked")),
                    "ai_generated": bool(manifest.get("ai_generated")),
                    "build_session": str(manifest.get("build_session") or ""),
                    "purgeable": bool(manifest.get("data_files")),
                }
            )
        return out

    def get(self, name: str) -> dict[str, Any] | None:
        return next((item for item in self.status() if item["name"] == name), None)
