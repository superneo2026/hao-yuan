from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


DEFAULT_SETTINGS: dict[str, str] = {
    "enabled": "1",
    "memory_enabled": "1",
    "skills_enabled": "1",
    # Auto-writing prompt-injected memories/skills is opt-in: candidates are
    # proposals until a user or an eval gate approves them.
    "memory_auto": "0",
    "skills_auto": "0",
    "share_enabled": "0",
    "safety_version": "0",
}

SAFETY_VERSION = "2"


class EvolutionStore:
    """Isolated SQLite store for the evolution plugin (WAL, best-effort)."""

    def __init__(self, base_dir: Path):
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.base_dir / "evolution.db"
        self.archive_dir = self.base_dir / "archive"
        self.archive_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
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
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    scope TEXT NOT NULL DEFAULT 'user',
                    owner TEXT NOT NULL DEFAULT 'default',
                    text TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'manual',
                    confidence REAL NOT NULL DEFAULT 0.8,
                    pinned INTEGER NOT NULL DEFAULT 0,
                    use_count INTEGER NOT NULL DEFAULT 0,
                    last_used_at TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_memories_scope_owner ON memories(scope, owner);
                CREATE TABLE IF NOT EXISTS proposals (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    action TEXT NOT NULL DEFAULT 'create',
                    name TEXT NOT NULL DEFAULT '',
                    payload TEXT NOT NULL DEFAULT '{}',
                    reason TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL,
                    resolved_at TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS skill_meta (
                    name TEXT PRIMARY KEY,
                    scope TEXT NOT NULL DEFAULT 'local',
                    status TEXT NOT NULL DEFAULT 'active',
                    source TEXT NOT NULL DEFAULT 'auto',
                    task_type TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    use_count INTEGER NOT NULL DEFAULT 0,
                    success_count INTEGER NOT NULL DEFAULT 0,
                    fail_count INTEGER NOT NULL DEFAULT 0,
                    last_used_at TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS skill_backups (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_skill_backups_name ON skill_backups(name, id);
                CREATE TABLE IF NOT EXISTS signals (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    run_id TEXT NOT NULL DEFAULT '',
                    type TEXT NOT NULL,
                    payload TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_signals_session ON signals(session_id);
                CREATE TABLE IF NOT EXISTS session_state (
                    session_id TEXT PRIMARY KEY,
                    processed_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS mutations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    actor TEXT NOT NULL DEFAULT 'system',
                    action TEXT NOT NULL,
                    target TEXT NOT NULL DEFAULT '',
                    before_hash TEXT NOT NULL DEFAULT '',
                    after_hash TEXT NOT NULL DEFAULT '',
                    reason TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                """
            )
            for key, value in DEFAULT_SETTINGS.items():
                conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES(?, ?)", (key, value))
            # One-time safety migration for existing installs: older builds
            # defaulted auto-write to on. Promote to proposals by default; the
            # user can re-enable auto-write explicitly in the evolution center.
            row = conn.execute("SELECT value FROM settings WHERE key='safety_version'").fetchone()
            current = str(row["value"] if row else "0")
            if current != SAFETY_VERSION:
                conn.execute(
                    "UPDATE settings SET value='0' WHERE key IN ('memory_auto','skills_auto')"
                )
                conn.execute(
                    "INSERT INTO settings(key, value) VALUES('safety_version', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (SAFETY_VERSION,),
                )

    # -- low level helpers -------------------------------------------------
    def _all(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [dict(row) for row in rows]

    def _one(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        rows = self._all(sql, params)
        return rows[0] if rows else None

    def _run(self, sql: str, params: tuple[Any, ...] = ()) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(sql, params)

    # -- settings ----------------------------------------------------------
    def get_settings(self) -> dict[str, str]:
        rows = self._all("SELECT key, value FROM settings")
        data = dict(DEFAULT_SETTINGS)
        data.update({row["key"]: str(row["value"]) for row in rows})
        return data

    def set_settings(self, values: dict[str, Any]) -> dict[str, str]:
        allowed = set(DEFAULT_SETTINGS)
        with self._lock, self._connect() as conn:
            for key, value in values.items():
                if key not in allowed:
                    continue
                conn.execute(
                    "INSERT INTO settings(key, value) VALUES(?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, "1" if _truthy(value) else "0"),
                )
        return self.get_settings()

    # -- memories ----------------------------------------------------------
    def list_memories(
        self,
        scope: str = "",
        owner: str = "",
        limit: int = 0,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if scope:
            clauses.append("scope=?")
            params.append(scope)
        if owner:
            clauses.append("owner=?")
            params.append(owner)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM memories {where} ORDER BY pinned DESC, updated_at DESC, rowid DESC"
        if limit and limit > 0:
            sql += " LIMIT ? OFFSET ?"
            params.extend([max(1, min(int(limit), 500)), max(0, int(offset))])
        return self._all(sql, tuple(params))

    def get_memory(self, mid: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM memories WHERE id=?", (mid,))

    def add_memory(
        self,
        text: str,
        scope: str = "user",
        owner: str = "default",
        source: str = "manual",
        confidence: float = 0.85,
    ) -> dict[str, Any]:
        mid = f"mem_{uuid.uuid4().hex[:12]}"
        ts = now()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO memories(id, scope, owner, text, source, confidence, created_at, updated_at) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                (mid, scope, owner, text, source, float(confidence), ts, ts),
            )
        return self.get_memory(mid) or {}

    def update_memory(self, mid: str, text: str | None = None, pinned: bool | None = None) -> dict[str, Any] | None:
        row = self.get_memory(mid)
        if not row:
            return None
        next_text = row["text"] if text is None else text
        next_pinned = row["pinned"] if pinned is None else (1 if pinned else 0)
        self._run(
            "UPDATE memories SET text=?, pinned=?, updated_at=? WHERE id=?",
            (next_text, next_pinned, now(), mid),
        )
        return self.get_memory(mid)

    def delete_memory(self, mid: str) -> bool:
        row = self.get_memory(mid)
        if not row:
            return False
        self._run("DELETE FROM memories WHERE id=?", (mid,))
        return True

    def touch_memory(self, mid: str) -> None:
        self._run("UPDATE memories SET use_count=use_count+1, last_used_at=? WHERE id=?", (now(), mid))

    # -- proposals ---------------------------------------------------------
    def list_proposals(self, status: str = "", kind: str = "") -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if status:
            clauses.append("status=?")
            params.append(status)
        if kind:
            clauses.append("kind=?")
            params.append(kind)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return self._all(f"SELECT * FROM proposals {where} ORDER BY rowid DESC", tuple(params))

    def get_proposal(self, pid: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM proposals WHERE id=?", (pid,))

    def add_proposal(self, kind: str, action: str, payload: dict[str, Any], reason: str = "") -> dict[str, Any]:
        pid = f"prop_{uuid.uuid4().hex[:12]}"
        name = str(payload.get("name") or "")
        self._run(
            "INSERT INTO proposals(id, kind, action, name, payload, reason, status, created_at) "
            "VALUES(?, ?, ?, ?, ?, ?, 'pending', ?)",
            (pid, kind, action, name, json.dumps(payload, ensure_ascii=False), reason[:500], now()),
        )
        return self.get_proposal(pid) or {}

    def resolve_proposal(self, pid: str, status: str) -> dict[str, Any] | None:
        self._run("UPDATE proposals SET status=?, resolved_at=? WHERE id=?", (status, now(), pid))
        return self.get_proposal(pid)

    # -- skills ------------------------------------------------------------
    def list_skill_meta(self) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM skill_meta ORDER BY updated_at DESC")

    def get_skill_meta(self, name: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM skill_meta WHERE name=?", (name,))

    def upsert_skill_meta(self, name: str, **fields: Any) -> dict[str, Any]:
        existing = self.get_skill_meta(name)
        ts = now()
        if existing is None:
            self._run(
                "INSERT INTO skill_meta(name, scope, status, source, task_type, title, description, created_at, updated_at) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    name,
                    str(fields.get("scope") or "local"),
                    str(fields.get("status") or "active"),
                    str(fields.get("source") or "auto"),
                    str(fields.get("task_type") or ""),
                    str(fields.get("title") or ""),
                    str(fields.get("description") or ""),
                    ts,
                    ts,
                ),
            )
        else:
            updates: list[str] = []
            params: list[Any] = []
            for key in ("scope", "status", "source", "task_type", "title", "description"):
                if key in fields:
                    updates.append(f"{key}=?")
                    params.append(str(fields[key] or ""))
            updates.append("updated_at=?")
            params.append(ts)
            params.append(name)
            self._run(f"UPDATE skill_meta SET {', '.join(updates)} WHERE name=?", tuple(params))
        return self.get_skill_meta(name) or {}

    def bump_skill_usage(self, name: str, *, success: bool | None = None) -> None:
        row = self.get_skill_meta(name)
        ts = now()
        if row is None:
            self.upsert_skill_meta(name, source="unknown")
        self._run("UPDATE skill_meta SET use_count=use_count+1, last_used_at=?, updated_at=? WHERE name=?", (ts, ts, name))
        if success is True:
            self._run("UPDATE skill_meta SET success_count=success_count+1 WHERE name=?", (name,))
        elif success is False:
            self._run("UPDATE skill_meta SET fail_count=fail_count+1 WHERE name=?", (name,))

    def add_skill_backup(self, name: str, content: str) -> None:
        self._run(
            "INSERT INTO skill_backups(name, content, created_at) VALUES(?, ?, ?)",
            (name, content, now()),
        )
        self._run(
            "DELETE FROM skill_backups WHERE name=? AND id NOT IN "
            "(SELECT id FROM skill_backups WHERE name=? ORDER BY id DESC LIMIT 20)",
            (name, name),
        )

    def latest_skill_backup(self, name: str) -> dict[str, Any] | None:
        return self._one("SELECT * FROM skill_backups WHERE name=? ORDER BY id DESC LIMIT 1", (name,))

    # -- signals -----------------------------------------------------------
    def add_signal(self, session_id: str, run_id: str, event_type: str, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False, default=str)
        if len(raw) > 6000:
            raw = raw[:6000]
        self._run(
            "INSERT INTO signals(session_id, run_id, type, payload, created_at) VALUES(?, ?, ?, ?, ?)",
            (session_id, run_id, event_type, raw, now()),
        )

    def session_signals(self, session_id: str) -> list[dict[str, Any]]:
        rows = self._all("SELECT * FROM signals WHERE session_id=? ORDER BY id ASC", (session_id,))
        for row in rows:
            try:
                row["payload"] = json.loads(row.get("payload") or "{}")
            except (ValueError, TypeError):
                row["payload"] = {}
        return rows

    def recent_signals(self, limit: int = 30) -> list[dict[str, Any]]:
        rows = self._all("SELECT * FROM signals ORDER BY id DESC LIMIT ?", (max(1, min(limit, 200)),))
        for row in rows:
            try:
                row["payload"] = json.loads(row.get("payload") or "{}")
            except (ValueError, TypeError):
                row["payload"] = {}
        return rows

    def signal_count(self) -> int:
        row = self._one("SELECT COUNT(*) AS n FROM signals")
        return int((row or {}).get("n") or 0)

    # -- session state -----------------------------------------------------
    def was_processed(self, session_id: str) -> bool:
        return self._one("SELECT session_id FROM session_state WHERE session_id=?", (session_id,)) is not None

    def mark_processed(self, session_id: str) -> None:
        self._run(
            "INSERT INTO session_state(session_id, processed_at) VALUES(?, ?) "
            "ON CONFLICT(session_id) DO UPDATE SET processed_at=excluded.processed_at",
            (session_id, now()),
        )

    # -- mutations ledger --------------------------------------------------
    def add_mutation(
        self,
        actor: str,
        action: str,
        target: str = "",
        before_hash: str = "",
        after_hash: str = "",
        reason: str = "",
    ) -> None:
        self._run(
            "INSERT INTO mutations(actor, action, target, before_hash, after_hash, reason, created_at) "
            "VALUES(?, ?, ?, ?, ?, ?, ?)",
            (actor, action, target, before_hash[:64], after_hash[:64], reason[:500], now()),
        )

    def list_mutations(self, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        return self._all(
            "SELECT * FROM mutations ORDER BY id DESC LIMIT ? OFFSET ?",
            (max(1, min(limit, 300)), max(0, int(offset))),
        )

    def counts(self) -> dict[str, int]:
        def count(table: str, where: str = "") -> int:
            row = self._one(f"SELECT COUNT(*) AS n FROM {table} {where}")
            return int((row or {}).get("n") or 0)

        return {
            "memories": count("memories"),
            "skills": count("skill_meta", "WHERE status='active'"),
            "archived_skills": count("skill_meta", "WHERE status='archived'"),
            "proposals": count("proposals", "WHERE status='pending'"),
            "signals": count("signals"),
            "mutations": count("mutations"),
        }


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}
