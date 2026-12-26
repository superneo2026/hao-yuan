from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from core.plugin_contract import plugin_data_dir

DEFAULTS = {
    "enabled": "1",
    "auto_collect": "1",
    "base_model": "Qwen3.5-2B",
    "local_endpoint": "",
}

_SIGNAL_EVENTS = frozenset({"route", "tool.start", "usage", "done", "error"})

PENDING_NOTE = "模型层自进化训练待优化上线（当前 Demo 链路只采集经验样本并导出 JSONL）"


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


class ModelService:
    def __init__(self, base_dir: Path | None = None):
        self.base_dir = Path(base_dir) if base_dir else plugin_data_dir("evolution-model")
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.base_dir / "model.db"
        self.exports_dir = self.base_dir / "exports"
        self.exports_dir.mkdir(parents=True, exist_ok=True)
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
                CREATE TABLE IF NOT EXISTS session_buffer (
                    session_id TEXT PRIMARY KEY,
                    task_type TEXT NOT NULL DEFAULT '',
                    kind TEXT NOT NULL DEFAULT '',
                    provider TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    tools_json TEXT NOT NULL DEFAULT '[]',
                    tokens_json TEXT NOT NULL DEFAULT '{}',
                    summary TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS samples (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL DEFAULT '',
                    task_type TEXT NOT NULL DEFAULT '',
                    kind TEXT NOT NULL DEFAULT '',
                    success INTEGER NOT NULL DEFAULT 0,
                    user_text TEXT NOT NULL DEFAULT '',
                    summary TEXT NOT NULL DEFAULT '',
                    tools_json TEXT NOT NULL DEFAULT '[]',
                    tokens_json TEXT NOT NULL DEFAULT '{}',
                    provider TEXT NOT NULL DEFAULT '',
                    model TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_samples_task ON samples(task_type, success);
                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT '',
                    detail TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS exports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    path TEXT NOT NULL DEFAULT '',
                    count INTEGER NOT NULL DEFAULT 0,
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
        return os.getenv("HAOYUAN_EVOLUTION_MODEL", "1").strip().lower() not in {"0", "false", "off", "no"}

    def settings(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            rows = {row["key"]: row["value"] for row in conn.execute("SELECT key, value FROM settings")}
        data = dict(DEFAULTS)
        data.update(rows)
        return {
            "enabled": _truthy(data.get("enabled")),
            "auto_collect": _truthy(data.get("auto_collect")),
            "base_model": str(data.get("base_model") or "Qwen3.5-2B"),
            "local_endpoint": str(data.get("local_endpoint") or ""),
            "stage": "demo_pending",
            "plugin_enabled": self.active,
            "effective_enabled": bool(self.active and self.env_enabled() and _truthy(data.get("enabled"))),
        }

    def update_settings(self, values: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            for key in ("enabled", "auto_collect"):
                if key in values and values[key] is not None:
                    conn.execute(
                        "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key, "1" if _truthy(values[key]) else "0"),
                    )
            for key in ("base_model", "local_endpoint"):
                if values.get(key) is not None:
                    conn.execute(
                        "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key, str(values[key])[:200]),
                    )
        return self.settings()

    def _enabled(self) -> bool:
        return bool(self.active and self.env_enabled() and self.settings().get("enabled"))

    # -- demo collection chain --------------------------------------------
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
                        "INSERT INTO session_buffer(session_id, task_type, kind, provider, model, updated_at) VALUES(?, ?, ?, ?, ?, ?) "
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
                elif event_type == "tool.start":
                    tool = str(data.get("tool") or "")
                    if not tool:
                        return
                    row = conn.execute("SELECT tools_json FROM session_buffer WHERE session_id=?", (session_id,)).fetchone()
                    tools = _json_list(row["tools_json"]) if row else []
                    if tool not in tools and len(tools) < 30:
                        tools.append(tool)
                    conn.execute(
                        "INSERT INTO session_buffer(session_id, tools_json, updated_at) VALUES(?, ?, ?) "
                        "ON CONFLICT(session_id) DO UPDATE SET tools_json=excluded.tools_json, updated_at=excluded.updated_at",
                        (session_id, json.dumps(tools, ensure_ascii=False), ts),
                    )
                elif event_type == "usage":
                    raw = json.dumps(data, ensure_ascii=False, default=str)[:800]
                    conn.execute(
                        "INSERT INTO session_buffer(session_id, tokens_json, updated_at) VALUES(?, ?, ?) "
                        "ON CONFLICT(session_id) DO UPDATE SET tokens_json=excluded.tokens_json, updated_at=excluded.updated_at",
                        (session_id, raw, ts),
                    )
                elif event_type in ("done", "error"):
                    text = str(data.get("summary") or data.get("text") or data.get("message") or "")[:600]
                    conn.execute(
                        "INSERT INTO session_buffer(session_id, summary, updated_at) VALUES(?, ?, ?) "
                        "ON CONFLICT(session_id) DO UPDATE SET summary=excluded.summary, updated_at=excluded.updated_at",
                        (session_id, text, ts),
                    )
        except Exception:
            pass

    async def on_session_finished(self, session_id: str) -> None:
        try:
            cfg = self.settings()
            if not (self.active and self.env_enabled() and cfg.get("enabled") and cfg.get("auto_collect")):
                return
            if self.harness is None:
                return
            session = await self.harness.storage.get_session(session_id)
            if not session:
                return
            messages = await self.harness.storage.list_messages(session_id, limit=4000)
            user_text = ""
            assistant_text = ""
            for row in messages:
                if row.get("role") == "user":
                    user_text = str(row.get("content") or "")[:1500]
                elif row.get("role") == "assistant" and str(row.get("content") or "").strip():
                    assistant_text = str(row.get("content") or "")[:1000]
            status = str(session.get("status") or "").lower()
            success = 1 if status in ("done", "idle", "completed") else 0
            ts = now()
            with self._lock, self._connect() as conn:
                buf = conn.execute("SELECT * FROM session_buffer WHERE session_id=?", (session_id,)).fetchone()
                if not buf:
                    task_type = "general"
                    kind = str(session.get("kind") or "")
                    provider = str(session.get("provider") or "")
                    model = str(session.get("model") or "")
                    tools_json = "[]"
                    tokens_json = "{}"
                    summary = ""
                else:
                    task_type = str(buf["task_type"] or "general")
                    kind = str(buf["kind"] or session.get("kind") or "")
                    provider = str(buf["provider"] or session.get("provider") or "")
                    model = str(buf["model"] or session.get("model") or "")
                    tools_json = str(buf["tools_json"] or "[]")
                    tokens_json = str(buf["tokens_json"] or "{}")
                    summary = str(buf["summary"] or "")
                if not user_text:
                    user_text = str(session.get("first_question") or session.get("title") or "")[:1500]
                if not summary:
                    summary = assistant_text
                if not user_text and not summary:
                    return
                conn.execute(
                    "INSERT INTO samples(session_id, task_type, kind, success, user_text, summary, tools_json, tokens_json, provider, model, created_at) "
                    "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (session_id, task_type, kind, success, user_text, summary, tools_json, tokens_json, provider, model, ts),
                )
                conn.execute(
                    "DELETE FROM samples WHERE id NOT IN (SELECT id FROM samples ORDER BY id DESC LIMIT 5000)"
                )
        except Exception:
            pass

    # -- demo API ----------------------------------------------------------
    def samples(self, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM samples ORDER BY id DESC LIMIT ? OFFSET ?",
                (max(1, min(limit, 500)), max(0, int(offset))),
            ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["tools"] = _json_list(item.get("tools_json"))
            item["tokens"] = _json_obj(item.get("tokens_json"))
            out.append(item)
        return out

    def export_jsonl(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            rows = [dict(row) for row in conn.execute("SELECT * FROM samples ORDER BY id ASC").fetchall()]
        path = self.exports_dir / f"experience-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            for row in rows:
                record = {
                    "session_id": row.get("session_id"),
                    "task_type": row.get("task_type"),
                    "kind": row.get("kind"),
                    "success": bool(row.get("success")),
                    "input": row.get("user_text"),
                    "output": row.get("summary"),
                    "tools": _json_list(row.get("tools_json")),
                    "tokens": _json_obj(row.get("tokens_json")),
                    "provider": row.get("provider"),
                    "model": row.get("model"),
                    "created_at": row.get("created_at"),
                }
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        count = len(rows)
        with self._lock, self._connect() as conn:
            conn.execute("INSERT INTO exports(path, count, created_at) VALUES(?, ?, ?)", (str(path), count, now()))
        return {"path": str(path), "count": count, "format": "jsonl"}

    def train_demo(self) -> dict[str, Any]:
        detail = PENDING_NOTE
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO jobs(kind, status, detail, created_at) VALUES('local_sft', 'pending_optimization', ?, ?)",
                (detail, now()),
            )
            job_id = cur.lastrowid
        return {"status": "pending_optimization", "message": detail, "job_id": job_id}

    def clear_samples(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM samples")
        return {"cleared": True}

    def overview(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) AS n FROM samples").fetchone()
            by_task = [dict(r) for r in conn.execute(
                "SELECT task_type, COUNT(*) AS n, COALESCE(SUM(success), 0) AS ok FROM samples GROUP BY task_type ORDER BY n DESC LIMIT 20"
            )]
            exports = [dict(r) for r in conn.execute("SELECT * FROM exports ORDER BY id DESC LIMIT 5")]
            jobs = [dict(r) for r in conn.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT 5")]
        return {
            "settings": self.settings(),
            "stage": "demo_pending",
            "pending_note": PENDING_NOTE,
            "counts": {"samples": int((total or {})["n"] if total else 0), "task_types": len(by_task)},
            "by_task_type": by_task,
            "recent_samples": self.samples(10),
            "exports": exports,
            "jobs": jobs,
        }


def _json_list(value: Any) -> list[Any]:
    try:
        data = json.loads(value or "[]")
        return data if isinstance(data, list) else []
    except (ValueError, TypeError):
        return []


def _json_obj(value: Any) -> dict[str, Any]:
    try:
        data = json.loads(value or "{}")
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


_SERVICES: dict[str, ModelService] = {}
_LOCK = threading.RLock()


def get_service() -> ModelService:
    with _LOCK:
        if "default" not in _SERVICES:
            _SERVICES["default"] = ModelService()
        return _SERVICES["default"]
