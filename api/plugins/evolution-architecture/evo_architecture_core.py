from __future__ import annotations

import asyncio
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from core.plugin_contract import plugin_data_dir

DEFAULTS = {
    "enabled": "1",
    "active_profile": "balanced",
    "auto_suggest": "0",
}

BUILTIN_PROFILES: dict[str, dict[str, str]] = {
    "balanced": {
        "title": "Balanced",
        "description": "Default safe workflow: inspect, plan when complex, make the smallest change, verify once.",
        "instructions": (
            "运行架构：均衡模式。先做只读勘察再修改；复杂任务先用 plan_task 拆解并持续 update_plan；"
            "修改后运行一次项目验证（测试/lint/build），通过后尽快收尾。避免重复读取未变化的文件。"
        ),
    },
    "plan-first": {
        "title": "Plan First",
        "description": "Decompose and verify step-by-step before broad edits; reduces drift on long tasks.",
        "instructions": (
            "运行架构：计划优先模式。开始前先用 plan_task 写出可验证步骤；每一步只做最小变更并更新计划状态；"
            "限制无效探索，遇到阻塞先分析根因再切换策略；结束时逐项核对计划与交付物。"
        ),
    },
    "verify-first": {
        "title": "Verify First",
        "description": "Read tests/acceptance criteria first, fix root cause, then run verification immediately.",
        "instructions": (
            "运行架构：验证优先模式。编码前先读取测试、验收脚本或需求契约；先复现失败再修改最小根因；"
            "修改后立刻运行验证命令；若同一失败指纹重复出现，停止重试并切换方案。"
        ),
    },
    "lite-fast": {
        "title": "Lite Fast",
        "description": "Low-overhead path for small, low-risk tasks: locate, patch, verify once.",
        "instructions": (
            "运行架构：轻量快速模式。只读取与任务直接相关的文件，避免全仓库扫描；直接做最小修改，运行一次验证并总结；"
            "若发现任务比预期复杂，立即回到勘察并说明原因。"
        ),
    },
}


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


class ArchitectureService:
    def __init__(self, base_dir: Path | None = None):
        self.base_dir = Path(base_dir) if base_dir else plugin_data_dir("evolution-architecture")
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.base_dir / "architecture.db"
        self._lock = threading.RLock()
        self.harness: Any = None
        self.active = True
        self._subscribed = False
        self._init()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _init(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS profiles (
                    name TEXT PRIMARY KEY,
                    title TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    instructions TEXT NOT NULL DEFAULT '',
                    builtin INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS assignments (
                    task_type TEXT PRIMARY KEY,
                    profile TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    profile TEXT NOT NULL,
                    previous TEXT NOT NULL DEFAULT '',
                    actor TEXT NOT NULL DEFAULT 'user',
                    created_at TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS suggestions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_type TEXT NOT NULL,
                    from_profile TEXT NOT NULL,
                    to_profile TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL DEFAULT '',
                    resolved_at TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    task_type TEXT NOT NULL DEFAULT '',
                    profile TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS outcomes (
                    session_id TEXT PRIMARY KEY,
                    task_type TEXT NOT NULL DEFAULT '',
                    profile TEXT NOT NULL DEFAULT '',
                    success INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT ''
                );
                """
            )
            for key, value in DEFAULTS.items():
                conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES(?, ?)", (key, value))
            ts = now()
            for name, item in BUILTIN_PROFILES.items():
                conn.execute(
                    "INSERT OR IGNORE INTO profiles(name, title, description, instructions, builtin, created_at, updated_at) "
                    "VALUES(?, ?, ?, ?, 1, ?, ?)",
                    (name, item["title"], item["description"], item["instructions"], ts, ts),
                )

    def bind(self, harness: Any) -> None:
        self.harness = harness

    @staticmethod
    def env_enabled() -> bool:
        return os.getenv("HAOYUAN_EVOLUTION_ARCHITECTURE", "1").strip().lower() not in {"0", "false", "off", "no"}

    def settings(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            rows = {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM settings")}
        data = dict(DEFAULTS)
        data.update(rows)
        active_profile = str(data.get("active_profile") or "balanced")
        if active_profile not in BUILTIN_PROFILES and active_profile not in self._profile_names():
            active_profile = "balanced"
        return {
            "enabled": _truthy(data.get("enabled")),
            "active_profile": active_profile,
            "auto_suggest": _truthy(data.get("auto_suggest")),
            "plugin_enabled": self.active,
            "effective_enabled": bool(self.active and self.env_enabled() and _truthy(data.get("enabled"))),
        }

    def _profile_names(self) -> set[str]:
        with self._lock, self._connect() as conn:
            return {row["name"] for row in conn.execute("SELECT name FROM profiles")}

    def profiles(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM profiles ORDER BY builtin DESC, name ASC").fetchall()
        return [dict(row) for row in rows]

    def update_settings(self, values: dict[str, Any]) -> dict[str, Any]:
        current = self.settings()
        with self._lock, self._connect() as conn:
            if values.get("enabled") is not None:
                conn.execute(
                    "INSERT INTO settings(key, value) VALUES('enabled', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    ("1" if _truthy(values["enabled"]) else "0",),
                )
            if values.get("auto_suggest") is not None:
                conn.execute(
                    "INSERT INTO settings(key, value) VALUES('auto_suggest', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    ("1" if _truthy(values["auto_suggest"]) else "0",),
                )
            if values.get("active_profile"):
                target = str(values["active_profile"])
                if target not in self._profile_names():
                    raise ValueError(f"unknown profile: {target}")
                if target != current.get("active_profile"):
                    conn.execute(
                        "INSERT INTO settings(key, value) VALUES('active_profile', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (target,),
                    )
                    conn.execute(
                        "INSERT INTO history(profile, previous, actor, created_at) VALUES(?, ?, ?, ?)",
                        (target, str(current.get("active_profile") or ""), "user", now()),
                    )
        return self.settings()

    def _profile_for_task(self, task_type: str) -> str:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT profile FROM assignments WHERE task_type=?", (task_type or "general",)).fetchone()
        if row and row["profile"] in self._profile_names():
            return str(row["profile"])
        return str(self.settings().get("active_profile") or "balanced")

    def _enabled(self) -> bool:
        return bool(self.active and self.env_enabled() and self.settings().get("enabled"))

    # -- learning / routing ------------------------------------------------
    async def on_event(self, session_id: str, event_type: str, payload: dict[str, Any]) -> None:
        if event_type != "route":
            return
        try:
            await asyncio.to_thread(self._on_event_sync, session_id, event_type, payload)
        except Exception:
            pass

    def _on_event_sync(self, session_id: str, event_type: str, payload: dict[str, Any]) -> None:
        try:
            if not self._enabled():
                return
            if event_type == "route":
                task_type = str((payload or {}).get("task_type") or "general")
                profile = self._profile_for_task(task_type)
                with self._lock, self._connect() as conn:
                    conn.execute(
                        "INSERT INTO sessions(session_id, task_type, profile, updated_at) VALUES(?, ?, ?, ?) "
                        "ON CONFLICT(session_id) DO UPDATE SET task_type=excluded.task_type, profile=excluded.profile, updated_at=excluded.updated_at",
                        (session_id, task_type, profile, now()),
                    )
        except Exception:
            pass

    async def on_session_finished(self, session_id: str) -> None:
        try:
            if not self._enabled() or self.harness is None:
                return
            session = await self.harness.storage.get_session(session_id)
            if not session:
                return
            success = 1 if str(session.get("status") or "").lower() in ("done", "idle", "completed") else 0
            with self._lock, self._connect() as conn:
                row = conn.execute("SELECT task_type, profile FROM sessions WHERE session_id=?", (session_id,)).fetchone()
                if not row:
                    return
                task_type = str(row["task_type"] or "general")
                profile = str(row["profile"] or "balanced")
                conn.execute(
                    "INSERT INTO outcomes(session_id, task_type, profile, success, created_at) VALUES(?, ?, ?, ?, ?) "
                    "ON CONFLICT(session_id) DO UPDATE SET task_type=excluded.task_type, profile=excluded.profile, success=excluded.success",
                    (session_id, task_type, profile, success, now()),
                )
                stats = conn.execute(
                    "SELECT COUNT(*) AS n, COALESCE(SUM(success), 0) AS ok FROM outcomes WHERE task_type=? AND profile=?",
                    (task_type, profile),
                ).fetchone()
                n = int((stats or {})["n"] or 0)
                ok = int((stats or {})["ok"] or 0)
                if n >= 5 and (ok / n) < 0.55:
                    best = conn.execute(
                        "SELECT profile, COUNT(*) AS n, COALESCE(SUM(success), 0) AS ok FROM outcomes "
                        "WHERE task_type=? GROUP BY profile ORDER BY (CAST(COALESCE(SUM(success), 0) AS REAL) / COUNT(*)) DESC LIMIT 1",
                        (task_type,),
                    ).fetchone()
                    target = str(best["profile"]) if best else "verify-first"
                    if target == profile or n < 5:
                        target = "verify-first" if profile != "verify-first" else "balanced"
                    existing = conn.execute(
                        "SELECT id FROM suggestions WHERE task_type=? AND from_profile=? AND to_profile=? AND status='pending'",
                        (task_type, profile, target),
                    ).fetchone()
                    if not existing:
                        conn.execute(
                            "INSERT INTO suggestions(task_type, from_profile, to_profile, reason, status, created_at) "
                            "VALUES(?, ?, ?, ?, 'pending', ?)",
                            (
                                task_type,
                                profile,
                                target,
                                f"在「{task_type}」任务上 {profile} 成功率 {ok}/{n} 偏低，建议尝试 {target}",
                                now(),
                            ),
                        )
        except Exception:
            pass

    # -- prompt injection --------------------------------------------------
    def prompt_context(self, session: dict[str, Any], kind: str = "", task_type: str = "", casual: bool = False, *args: Any, **kwargs: Any) -> str:
        try:
            if not self._enabled() or not isinstance(session, dict) or casual:
                return ""
            profile_name = self._profile_for_task(str(task_type or "general"))
            with self._lock, self._connect() as conn:
                row = conn.execute("SELECT * FROM profiles WHERE name=?", (profile_name,)).fetchone()
            if not row:
                return ""
            scope = ""
            if str(task_type or "") and self._profile_for_task(str(task_type or "")) != self.settings().get("active_profile"):
                scope = f"（仅用于 task type: {task_type}）"
            return (
                f"\n\n# Harness playbook · {row['title']} ({profile_name}){scope}\n"
                f"{row['instructions']}\n"
                "This runtime playbook is managed by the architecture-layer evolution plugin; it does not override safety or user instructions."
            )[:1600]
        except Exception:
            return ""

    # -- management --------------------------------------------------------
    def overview(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            assignments = [dict(r) for r in conn.execute("SELECT * FROM assignments ORDER BY task_type")]
            suggestions = [dict(r) for r in conn.execute("SELECT * FROM suggestions WHERE status='pending' ORDER BY id DESC LIMIT 20")]
            history = [dict(r) for r in conn.execute("SELECT * FROM history ORDER BY id DESC LIMIT 15")]
            stats = [
                dict(r)
                for r in conn.execute(
                    "SELECT task_type, profile, COUNT(*) AS runs, COALESCE(SUM(success), 0) AS successes "
                    "FROM outcomes GROUP BY task_type, profile ORDER BY runs DESC LIMIT 30"
                )
            ]
        for row in stats:
            runs = int(row.get("runs") or 0)
            row["success_rate"] = round(int(row.get("successes") or 0) / runs, 3) if runs else 0.0
        return {
            "settings": self.settings(),
            "profiles": self.profiles(),
            "assignments": assignments,
            "suggestions": suggestions,
            "history": history,
            "stats": stats,
        }

    def assign(self, task_type: str, profile: str = "") -> dict[str, Any]:
        task = (task_type or "").strip()
        if not task:
            raise ValueError("task_type required")
        with self._lock, self._connect() as conn:
            if not profile:
                conn.execute("DELETE FROM assignments WHERE task_type=?", (task,))
                return {"task_type": task, "profile": ""}
            if profile not in self._profile_names():
                raise ValueError(f"unknown profile: {profile}")
            conn.execute(
                "INSERT INTO assignments(task_type, profile, updated_at) VALUES(?, ?, ?) "
                "ON CONFLICT(task_type) DO UPDATE SET profile=excluded.profile, updated_at=excluded.updated_at",
                (task, profile, now()),
            )
        return {"task_type": task, "profile": profile}

    def resolve_suggestion(self, sid: int, apply: bool) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM suggestions WHERE id=?", (sid,)).fetchone()
            if not row:
                raise ValueError("suggestion not found")
            if row["status"] != "pending":
                return dict(row)
            status = "applied" if apply else "rejected"
            conn.execute("UPDATE suggestions SET status=?, resolved_at=? WHERE id=?", (status, now(), sid))
            if apply:
                conn.execute(
                    "INSERT INTO assignments(task_type, profile, updated_at) VALUES(?, ?, ?) "
                    "ON CONFLICT(task_type) DO UPDATE SET profile=excluded.profile, updated_at=excluded.updated_at",
                    (row["task_type"], row["to_profile"], now()),
                )
        return dict(row)

    def rollback(self) -> dict[str, Any]:
        current = self.settings()
        with self._lock, self._connect() as conn:
            last = conn.execute(
                "SELECT * FROM history ORDER BY id DESC LIMIT 1"
            ).fetchone()
            if not last:
                raise ValueError("没有可回滚的架构配置")
            target = str(last["previous"] or "")
            if not target or target == current.get("active_profile"):
                rows = conn.execute("SELECT * FROM history ORDER BY id DESC LIMIT 2").fetchall()
                target = str(rows[1]["profile"]) if len(rows) > 1 else "balanced"
            if target not in self._profile_names():
                target = "balanced"
            conn.execute(
                "INSERT INTO settings(key, value) VALUES('active_profile', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (target,),
            )
            conn.execute(
                "INSERT INTO history(profile, previous, actor, created_at) VALUES(?, ?, 'rollback', ?)",
                (target, str(current.get("active_profile") or ""), now()),
            )
        return {"active_profile": target}


_SERVICES: dict[str, ArchitectureService] = {}
_LOCK = threading.RLock()


def get_service() -> ArchitectureService:
    with _LOCK:
        if "default" not in _SERVICES:
            _SERVICES["default"] = ArchitectureService()
        return _SERVICES["default"]
