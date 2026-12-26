from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from typing import Any

from configs.configs import (
    AI_SKILLS_DIR,
    CONNECTOR_DIRS,
    DATA_DIR,
    DB_PATH,
    DEFAULT_AGENT,
    EVENTS_RETENTION_DAYS,
    GITIGNORE_PLUGINS_DIR,
    MAINTENANCE_INTERVAL,
    MAINTENANCE_VACUUM,
    PLUGINS_DIR,
    SKILLS_DIR,
    USER_PLUGINS_DIR,
    WORKSPACE_DIR,
)
from core.agents import AgentRegistry
from core.context import ContextManager
from core.events import EventBus
from core.gateway import ModelGateway
from core.jobs import JobManager
from core.plugin import PluginManager
from core.policy import PolicyEngine
from core.runtime import AgentRuntime
from core.session_manager import SessionManager
from core.snapshots import SnapshotManager
from core.storage import Storage
from core.subagents import SubagentManager
from core.tools import ToolRegistry
from harness.skills import SkillLibrary
from harness.supervisor import watch_loop as supervisor_watch_loop
from tools.builtin import register_builtin_tools


class Harness:
    def __init__(self):
        self.storage = Storage(DB_PATH)
        self.events = EventBus(self.storage)
        self.jobs = JobManager(self)
        self.subagents = SubagentManager(self)
        self.snapshots = SnapshotManager(self)
        self.skills = SkillLibrary(SKILLS_DIR, state_path=Path(DATA_DIR) / "skills_disabled.json")
        AI_SKILLS_DIR.mkdir(parents=True, exist_ok=True)
        self.skills.add_dir(AI_SKILLS_DIR, "ai")
        self.tools = ToolRegistry()
        self.agents = AgentRegistry()
        # 默认角色：可经设置(/api/settings/default_agent 或角色中心的“设为默认”)配置，
        # 未配置时回退内置常量 DEFAULT_AGENT；boot 时从存储加载。
        self.default_agent = DEFAULT_AGENT
        self.gateway = ModelGateway()
        self.policy = PolicyEngine(self.storage)
        self.context = ContextManager(self.storage, self.gateway)
        register_builtin_tools(self.tools, source="core")
        self.plugin_routers: list[Any] = []
        self.plugin_middlewares: list[Any] = []
        self.plugin_hooks: dict[str, list] = {}
        self._route_lock = threading.RLock()
        self.app: Any = None
        self.plugins = PluginManager(
            self,
            PLUGINS_DIR,
            DB_PATH,
            extra_dirs=(GITIGNORE_PLUGINS_DIR, USER_PLUGINS_DIR),
            connector_dirs=CONNECTOR_DIRS,
        )
        self.plugins.discover()
        self.plugins.load()
        self.runtime = AgentRuntime(self)
        self.manager = SessionManager(self.storage, self.runtime)
        self.runtime.manager = self.manager
        # AI supervisor is a built-in capability, not an installable plugin.
        self.supervisor_task: asyncio.Task | None = None
        self.maintenance_task: asyncio.Task | None = None
        self._booted = False

    async def boot(self) -> None:
        if self._booted:
            return
        await self.storage.init()
        self.skills.load_all()
        try:
            self.default_agent = await self.storage.get_setting("default_agent", DEFAULT_AGENT) or DEFAULT_AGENT
        except Exception:
            self.default_agent = DEFAULT_AGENT
        self.events.start()
        self.jobs.bind_loop()
        await self.plugins.startup()
        try:
            await self.manager.resume_interrupted()
        except Exception as exc:
            print(f"[harness] resume scan failed: {exc}")
        if self.supervisor_task is None or self.supervisor_task.done():
            self.supervisor_task = asyncio.create_task(supervisor_watch_loop(self))
        if self.maintenance_task is None or self.maintenance_task.done():
            self.maintenance_task = asyncio.create_task(self._maintenance_loop())
        self._booted = True

    async def _maintenance_loop(self) -> None:
        """Fold the WAL back and optimize SQLite on a schedule.

        A crashed/restarted long task can leave a large WAL; compacting it
        keeps the 48h workload from bloating the database indefinitely.
        """
        await asyncio.sleep(min(300.0, max(30.0, MAINTENANCE_INTERVAL)))
        while True:
            try:
                result = await self.storage.maintenance(
                    vacuum=MAINTENANCE_VACUUM, prune_days=EVENTS_RETENTION_DAYS
                )
                await self.events.emit(
                    "*",
                    "maintenance.compacted",
                    {"vacuum": result.get("vacuum"), "events_pruned": result.get("events_pruned", 0)},
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                print(f"[harness] maintenance failed: {exc}")
            await asyncio.sleep(MAINTENANCE_INTERVAL)

    async def shutdown(self) -> None:
        if self.maintenance_task:
            self.maintenance_task.cancel()
            try:
                await self.maintenance_task
            except (asyncio.CancelledError, Exception):
                pass
            self.maintenance_task = None
        if self.supervisor_task:
            self.supervisor_task.cancel()
            try:
                await self.supervisor_task
            except (asyncio.CancelledError, Exception):
                pass
            self.supervisor_task = None
        await self.plugins.shutdown()
        try:
            await self.gateway.aclose()
        except Exception:
            pass
        try:
            await self.jobs.shutdown()
        except Exception:
            pass
        try:
            await self.subagents.shutdown()
        except Exception:
            pass
        for task in list(self.manager.tasks.values()):
            task.cancel()
        await self.events.stop()

    def plugin_status(self) -> list[dict[str, Any]]:
        return self.plugins.status()

    def refresh_catalogs(self) -> None:
        """Reload skills and discover newly written plugins after an AI build."""
        try:
            self.skills.load_all()
        except Exception:
            pass
        try:
            self.plugins.discover()
        except Exception:
            pass

    def attach_app(self, app: Any) -> None:
        self.app = app

    def _route_insert_index(self) -> int:
        from starlette.routing import Mount

        routes = self.app.router.routes if self.app else []
        for index, route in enumerate(routes):
            if isinstance(route, Mount):
                return index
        return len(routes)

    @staticmethod
    def _route_identity(route: Any) -> tuple[str, frozenset[str], str] | None:
        path = getattr(route, "path", None)
        if not isinstance(path, str):
            return None
        methods = getattr(route, "methods", None)
        return (path, frozenset(methods or ()), route.__class__.__name__)

    def mount_plugin_routers(self, routers: list[Any], name: str = "") -> None:
        if self.app is None or not routers:
            return
        with self._route_lock:
            routes = list(self.app.router.routes)
            seen = {id(route) for route in routes}
            occupied = {key for route in routes if (key := self._route_identity(route)) is not None}
            index = self._route_insert_index()
            added: list[Any] = []
            conflict = ""
            for router in routers:
                for route in getattr(router, "routes", []):
                    if id(route) in seen:
                        continue
                    key = self._route_identity(route)
                    if key is not None and key in occupied:
                        conflict = conflict or key[0]
                        continue
                    added.append(route)
                    seen.add(id(route))
                    if key is not None:
                        occupied.add(key)
            if added:
                self.app.router.routes = routes[:index] + added + routes[index:]
            if conflict and name:
                self.plugins.errors[name] = f"route conflict: {conflict}"

    def mount_all_plugin_routers(self) -> None:
        for name, manifest in self.plugins.manifests.items():
            if self.plugins.loaded.get(name):
                self.mount_plugin_routers(self.plugins.routers_for(name), name)

    def unmount_plugin_routers(self, routers: list[Any]) -> None:
        if self.app is None or not routers:
            return
        with self._route_lock:
            remove: set[int] = set()
            for router in routers:
                for route in getattr(router, "routes", []):
                    remove.add(id(route))
            if remove:
                self.app.router.routes = [route for route in self.app.router.routes if id(route) not in remove]

    async def set_plugin_enabled(self, name: str, enabled: bool) -> bool:
        await self.storage.set_plugin_state(name, enabled)
        if name in self.plugins.enabled:
            self.plugins.enabled[name] = enabled
        manifest = self.plugins.manifests.get(name) or {}
        if manifest.get("always_load"):
            if enabled and not self.plugins.loaded.get(name):
                loaded = await self.plugins.load_one(name)
                if loaded:
                    self.mount_plugin_routers(self.plugins.routers_for(name), name)
            return True
        if enabled:
            loaded = await self.plugins.load_one(name)
            if loaded:
                self.mount_plugin_routers(self.plugins.routers_for(name), name)
            return loaded
        routers = self.plugins.routers_for(name)
        await self.plugins.unload_one(name)
        self.unmount_plugin_routers(routers)
        return True

    async def call_hook(self, name: str, *args, **kwargs) -> list[Any]:
        results = []
        for callback in list(self.plugin_hooks.get(name, [])):
            try:
                result = callback(*args, **kwargs)
                if asyncio.iscoroutine(result):
                    result = await result
                results.append(result)
            except Exception:
                continue
        return results

    def call_hook_sync(self, name: str, *args, **kwargs) -> list[Any]:
        """Call synchronous hooks only (used while assembling the system prompt).

        Async callbacks are skipped; exceptions are swallowed so a failing plugin
        can never block a run.
        """
        results = []
        for callback in list(self.plugin_hooks.get(name, [])):
            try:
                result = callback(*args, **kwargs)
                if asyncio.iscoroutine(result):
                    result.close()
                    continue
                results.append(result)
            except Exception:
                continue
        return results


_harness: Harness | None = None
_boot_lock = asyncio.Lock()


def harness_instance() -> Harness:
    global _harness
    if _harness is None:
        _harness = Harness()
    return _harness


async def init_harness() -> Harness:
    global _harness
    async with _boot_lock:
        harness = harness_instance()
        await harness.boot()
    return harness


async def get_harness() -> Harness:
    return harness_instance()
