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
    "auto_hints": "1",
    "min_samples": "5",
    "low_success_threshold": "0.4",
}

_SIGNAL_EVENTS = frozenset({"route", "tool.end"})


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


class PolicyService:
    def __init__(self, base_dir: Path | None = None):
        self.base_dir = Path(base_dir) if base_dir else plugin_data_dir("evolution-policy")
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.base_dir / "policy.db"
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
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    task_type TEXT NOT NULL DEFAULT '',
                    kind TEXT NOT NULL DEFAULT '',
                    provider TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS tool_stats (
                    task_type TEXT NOT NULL,
                    tool TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    successes INTEGER NOT NULL DEFAULT 0,
                    failures INTEGER NOT NULL DEFAULT 0,
                    total_ms INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY(task_type, tool)
                );
                CREATE TABLE IF NOT EXISTS route_stats (
                    task_type TEXT NOT NULL,
                    provider TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    runs INTEGER NOT NULL DEFAULT 0,
                    successes INTEGER NOT NULL DEFAULT 0,
                    failures INTEGER NOT NULL DEFAULT 0,
                    steps INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY(task_type, provider, model)
                );
                CREATE TABLE IF NOT EXISTS outcome_log (
                    session_id TEXT PRIMARY KEY,
                    task_type TEXT NOT NULL DEFAULT '',
                    success INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT ''
                );
                """
            )
            for key, value in DEFAULTS.items():
                conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES(?, ?)", (key, value))

    def bind(self, harness: Any) -> None:
        self.harness = harness

    @staticmethod
    def env_enabled() -> bool:
        return os.getenv("HAOYUAN_EVOLUTION_POLICY", "1").strip().lower() not in {"0", "false", "off", "no"}

    def settings(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            rows = {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM settings")}
        data = dict(DEFAULTS)
        data.update(rows)
        return {
            "enabled": _truthy(data.get("enabled")),
            "auto_hints": _truthy(data.get("auto_hints")),
            "min_samples": max(2, int(data.get("min_samples") or 5)),
            "low_success_threshold": float(data.get("low_success_threshold") or 0.4),
            "plugin_enabled": self.active,
            "effective_enabled": bool(self.active and _truthy(data.get("enabled"))),
        }

    def update_settings(self, values: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            for key in ("enabled", "auto_hints"):
                if key in values and values[key] is not None:
                    conn.execute(
                        "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key, "1" if _truthy(values[key]) else "0"),
                    )
            if values.get("min_samples") is not None:
                try:
                    value = max(2, min(100, int(values["min_samples"])))
                except (TypeError, ValueError):
                    value = 5
                conn.execute(
                    "INSERT INTO settings(key, value) VALUES('min_samples', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (str(value),),
                )
            if values.get("low_success_threshold") is not None:
                try:
                    value = max(0.05, min(0.95, float(values["low_success_threshold"])))
                except (TypeError, ValueError):
                    value = 0.4
                conn.execute(
                    "INSERT INTO settings(key, value) VALUES('low_success_threshold', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (str(value),),
                )
        return self.settings()

    def _enabled(self) -> bool:
        return bool(self.active and self.env_enabled() and self.settings().get("enabled"))

    # -- learning ----------------------------------------------------------
    async def on_event(self, session_id: str, event_type: str, payload: dict[str, Any]) -> None:
        if event_type not in _SIGNAL_EVENTS:
            return
        try:
            await asyncio.to_thread(self._on_event_sync, session_id, event_type, payload)
        except Exception:
            pass

    def _on_event_sync(self, session_id: str, event_type: str, payload: dict[str, Any]) -> None:
        try:
            if not self._enabled():
                return
            data = payload or {}
            ts = now()
            with self._lock, self._connect() as conn:
                if event_type == "route":
                    conn.execute(
                        "INSERT INTO sessions(session_id, task_type, kind, provider, model, updated_at) VALUES(?, ?, ?, ?, ?, ?) "
                        "ON CONFLICT(session_id) DO UPDATE SET task_type=excluded.task_type, kind=excluded.kind, "
                        "provider=excluded.provider, model=excluded.model, updated_at=excluded.updated_at",
                        (
                            session_id,
                            str(data.get("task_type") or "general"),
                            str(data.get("kind") or ""),
                            str(data.get("provider") or ""),
                            str(data.get("model") or ""),
                            ts,
                        ),
                    )
                elif event_type == "tool.end":
                    row = conn.execute("SELECT task_type FROM sessions WHERE session_id=?", (session_id,)).fetchone()
                    task_type = str(row["task_type"]) if row else "general"
                    tool = str(data.get("tool") or "")
                    if not tool:
                        return
                    ok = bool(data.get("ok"))
                    ms = int(data.get("ms") or 0)
                    conn.execute(
                        "INSERT INTO tool_stats(task_type, tool, attempts, successes, failures, total_ms, updated_at) "
                        "VALUES(?, ?, 1, ?, ?, ?, ?) "
                        "ON CONFLICT(task_type, tool) DO UPDATE SET attempts=attempts+1, "
                        "successes=successes+excluded.successes, failures=failures+excluded.failures, "
                        "total_ms=total_ms+excluded.total_ms, updated_at=excluded.updated_at",
                        (task_type, tool, 1 if ok else 0, 0 if ok else 1, ms, ts),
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
            status = str(session.get("status") or "").lower()
            success = 1 if status in ("done", "idle", "completed") else 0
            ts = now()
            with self._lock, self._connect() as conn:
                row = conn.execute("SELECT task_type, provider, model FROM sessions WHERE session_id=?", (session_id,)).fetchone()
                if not row:
                    return
                conn.execute(
                    "INSERT INTO route_stats(task_type, provider, model, runs, successes, failures, updated_at) "
                    "VALUES(?, ?, ?, 1, ?, ?, ?) "
                    "ON CONFLICT(task_type, provider, model) DO UPDATE SET runs=runs+1, "
                    "successes=successes+excluded.successes, failures=failures+excluded.failures, updated_at=excluded.updated_at",
                    (
                        str(row["task_type"] or "general"),
                        str(row["provider"] or ""),
                        str(row["model"] or ""),
                        success,
                        0 if success else 1,
                        ts,
                    ),
                )
                conn.execute(
                    "INSERT INTO outcome_log(session_id, task_type, success, created_at) VALUES(?, ?, ?, ?) "
                    "ON CONFLICT(session_id) DO UPDATE SET task_type=excluded.task_type, success=excluded.success",
                    (session_id, str(row["task_type"] or "general"), success, ts),
                )
        except Exception:
            pass

    # -- hints -------------------------------------------------------------
    def _tool_rows(self, task_type: str = "", limit: int = 0, offset: int = 0) -> list[dict[str, Any]]:
        params: list[Any] = []
        if task_type:
            sql = "SELECT * FROM tool_stats WHERE task_type=? ORDER BY attempts DESC, tool ASC"
            params.append(task_type)
        else:
            sql = "SELECT * FROM tool_stats ORDER BY attempts DESC, task_type ASC, tool ASC"
        if limit and limit > 0:
            sql += " LIMIT ? OFFSET ?"
            params.extend([max(1, min(int(limit), 200)), max(0, int(offset))])
        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [dict(row) for row in rows]

    def hints_for(self, task_type: str) -> list[str]:
        cfg = self.settings()
        if not cfg.get("auto_hints"):
            return []
        min_samples = int(cfg.get("min_samples") or 5)
        threshold = float(cfg.get("low_success_threshold") or 0.4)
        hints: list[str] = []
        rows = self._tool_rows(task_type or "general")
        for row in rows:
            attempts = int(row.get("attempts") or 0)
            if attempts < min_samples:
                continue
            successes = int(row.get("successes") or 0)
            failures = int(row.get("failures") or 0)
            rate = successes / attempts if attempts else 0.0
            tool = row.get("tool")
            if rate <= threshold:
                hints.append(
                    f"- 在「{row['task_type']}」类任务中，工具 `{tool}` 失败率偏高（{failures}/{attempts} 次失败）。"
                    "调用它前先确认参数、工作区路径与依赖；连续失败 2 次后应切换策略而不是原地重试。"
                )
            elif rate >= 0.85 and attempts >= min_samples:
                hints.append(
                    f"- 在「{row['task_type']}」类任务中，工具 `{tool}` 成功率较高（{successes}/{attempts}）。"
                    "优先把它作为首选路径，但仍需以实际工具结果为准。"
                )
        return hints[:6]

    def prompt_context(self, session: dict[str, Any], kind: str = "", task_type: str = "", casual: bool = False, *args: Any, **kwargs: Any) -> str:
        try:
            if not self._enabled() or not isinstance(session, dict):
                return ""
            task = str(task_type or "general")
            hints = self.hints_for(task)
            if not hints:
                return ""
            return (
                "\n\n# Learned policy hints (behavior layer)\n"
                "The following hints come from historical success/failure statistics for this task type. "
                "They are suggestions, not hard rules; current tool results and user instructions win.\n"
                + "\n".join(hints)
            )[:1800]
        except Exception:
            return ""

    def overview(self, limit: int = 40, offset: int = 0) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            task_rows = conn.execute("SELECT task_type, COUNT(*) AS n FROM tool_stats GROUP BY task_type ORDER BY n DESC").fetchall()
            tool_total = conn.execute("SELECT COUNT(*) AS n FROM tool_stats").fetchone()
            route_rows = conn.execute(
                "SELECT * FROM route_stats ORDER BY runs DESC LIMIT 20"
            ).fetchall()
            outcome = conn.execute("SELECT COUNT(*) AS n, COALESCE(SUM(success), 0) AS ok FROM outcome_log").fetchone()
        task_types = [row["task_type"] for row in task_rows[:8]]
        hints = {task: self.hints_for(task) for task in task_types}
        page_size = max(1, min(int(limit or 40), 200))
        rows = self._tool_rows(limit=page_size, offset=max(0, int(offset)))
        for row in rows:
            attempts = int(row.get("attempts") or 0)
            row["success_rate"] = round((int(row.get("successes") or 0) / attempts), 3) if attempts else 0.0
        return {
            "settings": self.settings(),
            "counts": {
                "tools": int((tool_total or {})["n"] if tool_total else 0),
                "task_types": len(task_rows),
                "outcomes": int((outcome or {})["n"] if outcome else 0),
                "successes": int((outcome or {})["ok"] if outcome else 0),
            },
            "tool_stats": rows,
            "route_stats": [dict(row) for row in route_rows],
            "hints": hints,
        }

    def reset(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM tool_stats")
            conn.execute("DELETE FROM route_stats")
            conn.execute("DELETE FROM sessions")
            conn.execute("DELETE FROM outcome_log")
        return {"reset": True}


_SERVICES: dict[str, PolicyService] = {}
_LOCK = threading.RLock()


def get_service() -> PolicyService:
    with _LOCK:
        if "default" not in _SERVICES:
            _SERVICES["default"] = PolicyService()
        return _SERVICES["default"]
