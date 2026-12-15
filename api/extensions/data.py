from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Query

from configs.configs import prefix
from core.harness import get_harness
from core.redact import redact_text
from extensions.common import fail, ok

router = APIRouter(prefix=prefix, tags=["data"])

_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# 时间列按优先级选择，用于“保留最近 N 天”和展示数据跨度。
_TIME_COLUMNS = ("created_at", "day", "acked_at", "installed_at", "updated_at", "resolved_at")
# 核心配置表不允许通过本面板删除，避免误清空导致引擎失效。
_PROTECTED_TABLES = {"settings", "plugins"}
# 行数很大的追加型表（events/messages）用 rowid 端点取时间，避免全表扫描拖慢读取。
_LARGE_TABLE_ROWS = 20000
# 数据库过大时跳过 dbstat 全库扫描，避免管理页本身长时间占用读锁。
_SIZE_SCAN_MAX_PAGES = 150_000


def _db_path(harness) -> Path:
    return Path(harness.storage.db_path)


async def _scalar(db, sql: str, params: tuple = ()) -> Any:
    async with db.execute(sql, params) as cur:
        row = await cur.fetchone()
    return row[0] if row else None


async def _columns(db, table: str) -> list[str]:
    async with db.execute(f'PRAGMA table_info("{table}")') as cur:
        rows = await cur.fetchall()
    return [row["name"] for row in rows]


async def _table_names(db) -> list[str]:
    async with db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ) as cur:
        rows = await cur.fetchall()
    return [row["name"] for row in rows]


def _pick_time_column(columns: list[str]) -> str:
    for name in _TIME_COLUMNS:
        if name in columns:
            return name
    return ""


def _span_days(oldest: str | None, newest: str | None) -> int | None:
    try:
        start = datetime.strptime(str(oldest)[:10], "%Y-%m-%d")
        end = datetime.strptime(str(newest)[:10], "%Y-%m-%d")
    except (TypeError, ValueError):
        return None
    return max(0, (end - start).days)


def _shorten(text: Any, limit: int) -> str:
    value = str(text or "")
    if len(value) > limit:
        return value[:limit] + f"\n…（已截断，共 {len(value)} 字符）"
    return value


def _parse_tool_calls(raw: Any) -> list[dict[str, str]]:
    """把 assistant.tool_args 里的 OpenAI tool_calls 数组解析成可展示的调用列表。"""
    if not raw:
        return []
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except (ValueError, TypeError):
        return []
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return []
    calls: list[dict[str, str]] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        fn = item.get("function") if isinstance(item.get("function"), dict) else item
        name = str(fn.get("name") or item.get("name") or "").strip()
        args = fn.get("arguments", item.get("arguments", ""))
        if isinstance(args, (dict, list)):
            args = json.dumps(args, ensure_ascii=False)
        if name:
            calls.append({"name": name, "arguments": _shorten(args, 1500)})
    return calls


def _parse_tool_result(raw: Any) -> tuple[str, bool | None]:
    """tool.content 通常是 {"ok":true,"result":...}，抽取为纯文本结果。"""
    text = str(raw or "")
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        data = None
    if isinstance(data, dict):
        ok = bool(data["ok"]) if "ok" in data else None
        result = data.get("result", data.get("summary", data.get("output", text)))
        if not isinstance(result, str):
            result = json.dumps(result, ensure_ascii=False)
        return _shorten(result, 8000), ok
    return _shorten(text, 8000), None


async def _table_sizes(db, page_count: int) -> dict[str, int]:
    if page_count > _SIZE_SCAN_MAX_PAGES:
        return {}
    sizes: dict[str, int] = {}
    try:
        async with db.execute("SELECT name, SUM(pgsize) AS bytes FROM dbstat GROUP BY name") as cur:
            async for row in cur:
                name = row["name"]
                if name:
                    sizes[name] = int(row["bytes"] or 0)
    except Exception:
        return {}
    return sizes


async def _describe_tables(db, page_count: int) -> list[dict[str, Any]]:
    sizes = await _table_sizes(db, page_count)
    items: list[dict[str, Any]] = []
    for name in await _table_names(db):
        columns = await _columns(db, name)
        time_column = _pick_time_column(columns)
        try:
            count = int(await _scalar(db, f'SELECT COUNT(*) FROM "{name}"') or 0)
        except Exception:
            count = 0
        oldest = newest = None
        if time_column and count:
            try:
                if count > _LARGE_TABLE_ROWS:
                    oldest = await _scalar(db, f'SELECT "{time_column}" FROM "{name}" ORDER BY rowid ASC LIMIT 1')
                    newest = await _scalar(db, f'SELECT "{time_column}" FROM "{name}" ORDER BY rowid DESC LIMIT 1')
                else:
                    oldest = await _scalar(db, f'SELECT MIN("{time_column}") FROM "{name}"')
                    newest = await _scalar(db, f'SELECT MAX("{time_column}") FROM "{name}"')
            except Exception:
                oldest = newest = None
        items.append(
            {
                "name": name,
                "rows": count,
                "time_column": time_column,
                "oldest": oldest or "",
                "newest": newest or "",
                "span_days": _span_days(oldest, newest),
                "size_bytes": sizes.get(name, 0),
                "protected": name in _PROTECTED_TABLES,
            }
        )
    return items


@router.get("/data/overview")
async def overview():
    harness = await get_harness()
    path = _db_path(harness)
    async with harness.storage.connect() as db:
        await db.execute("PRAGMA busy_timeout=15000")
        page_size = int(await _scalar(db, "PRAGMA page_size") or 0)
        page_count = int(await _scalar(db, "PRAGMA page_count") or 0)
        freelist = int(await _scalar(db, "PRAGMA freelist_count") or 0)
        journal_mode = str(await _scalar(db, "PRAGMA journal_mode") or "")
        tables = await _describe_tables(db, page_count)
    wal = path.with_name(path.name + "-wal")
    oldest = min((item["oldest"] for item in tables if item["oldest"]), default="")
    newest = max((item["newest"] for item in tables if item["newest"]), default="")
    try:
        keep_days = int(await harness.storage.get_setting("data_retention_days", "0") or 0)
    except Exception:
        keep_days = 0
    return ok(
        {
            "db_path": str(path),
            "db_size": path.stat().st_size if path.exists() else 0,
            "wal_size": wal.stat().st_size if wal.exists() else 0,
            "db_bytes": page_size * page_count,
            "page_size": page_size,
            "page_count": page_count,
            "freelist_count": freelist,
            "reclaimable_bytes": freelist * page_size,
            "effective_bytes": max(0, page_count - freelist) * page_size,
            "journal_mode": journal_mode,
            "tables": tables,
            "table_count": len(tables),
            "total_rows": sum(item["rows"] for item in tables),
            "oldest": oldest,
            "newest": newest,
            "span_days": _span_days(oldest, newest),
            "keep_days": keep_days,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
    )


@router.get("/data/rows")
async def rows(
    table: str = Query(...),
    page: int = Query(1),
    page_size: int = Query(50),
    order: str = Query("desc"),
):
    harness = await get_harness()
    async with harness.storage.connect() as db:
        await db.execute("PRAGMA busy_timeout=15000")
        names = await _table_names(db)
        if table not in names or not _NAME_RE.match(table):
            return fail("数据表不存在", 404)
        columns = await _columns(db, table)
        # 始终按 rowid 排序：追加型大表（events/messages）的时间列没有索引，
        # 按时间排序会回表扫描整张表；rowid 是 B-tree 主键，分页稳定且快。
        order_column = "rowid"
        direction = "ASC" if str(order).lower() == "asc" else "DESC"
        page = max(1, int(page))
        page_size = max(1, min(int(page_size), 200))
        total = int(await _scalar(db, f'SELECT COUNT(*) FROM "{table}"') or 0)
        offset = (page - 1) * page_size
        try:
            sql = (
                f'SELECT rowid AS "_rowid", * FROM "{table}" '
                f'ORDER BY "{order_column}" {direction}, rowid {direction} LIMIT ? OFFSET ?'
            )
            async with db.execute(sql, (page_size, offset)) as cur:
                raw = await cur.fetchall()
        except Exception:
            async with db.execute(
                f'SELECT * FROM "{table}" LIMIT ? OFFSET ?', (page_size, offset)
            ) as cur:
                raw = await cur.fetchall()
    items: list[dict[str, Any]] = []
    for row in raw:
        record: dict[str, Any] = {}
        for key in row.keys():
            if key == "_rowid":
                continue
            value = row[key]
            if isinstance(value, str) and len(value) > 800:
                value = value[:800] + f"… (+{len(row[key]) - 800} 字符)"
            record[key] = value
        items.append(record)
    return ok(
        {
            "table": table,
            "columns": columns,
            "total": total,
            "page": page,
            "page_size": page_size,
            "pages": max(1, (total + page_size - 1) // page_size),
            "rows": items,
        }
    )


@router.get("/data/conversations")
async def conversations(page: int = Query(1), page_size: int = Query(20), q: str = Query("")):
    """按会话聚合的对话列表，可按标题或消息内容搜索。"""
    harness = await get_harness()
    page = max(1, int(page))
    page_size = max(1, min(int(page_size), 100))
    query = (q or "").strip()
    like = f"%{query}%"
    params: list[Any] = []
    where = ""
    if query:
        where = (
            " WHERE (s.title LIKE ? OR EXISTS ("
            "SELECT 1 FROM messages m2 WHERE m2.session_id=s.id AND m2.content LIKE ?))"
        )
        params = [like, like]
    async with harness.storage.connect() as db:
        await db.execute("PRAGMA busy_timeout=15000")
        total = int(await _scalar(db, "SELECT COUNT(*) FROM sessions s" + where, tuple(params)) or 0)
        offset = (page - 1) * page_size
        sql = (
            "SELECT s.id, s.title, s.status, s.provider, s.model, s.created_at, s.updated_at,"
            " (SELECT COUNT(*) FROM messages m WHERE m.session_id=s.id) AS message_count,"
            " (SELECT m.content FROM messages m WHERE m.session_id=s.id AND m.role<>'tool'"
            "  AND TRIM(COALESCE(m.content,''))<>'' ORDER BY m.rowid DESC LIMIT 1) AS last_content,"
            " (SELECT m.role FROM messages m WHERE m.session_id=s.id AND m.role<>'tool'"
            "  AND TRIM(COALESCE(m.content,''))<>'' ORDER BY m.rowid DESC LIMIT 1) AS last_role,"
            " (SELECT m.created_at FROM messages m WHERE m.session_id=s.id AND m.role<>'tool'"
            "  AND TRIM(COALESCE(m.content,''))<>'' ORDER BY m.rowid DESC LIMIT 1) AS last_at"
            " FROM sessions s"
            + where
            + " ORDER BY s.updated_at DESC LIMIT ? OFFSET ?"
        )
        async with db.execute(sql, tuple(params) + (page_size, offset)) as cur:
            raw = await cur.fetchall()
    items: list[dict[str, Any]] = []
    for row in raw:
        item = dict(row)
        preview = " ".join(str(item.get("last_content") or "").split())
        item["last_content"] = preview[:160]
        item["message_count"] = int(item.get("message_count") or 0)
        items.append(item)
    return ok(
        {
            "items": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "pages": max(1, (total + page_size - 1) // page_size),
            "query": query,
        }
    )


@router.get("/data/conversations/{session_id}/messages")
async def conversation_messages(
    session_id: str,
    page: int = Query(1),
    page_size: int = Query(50),
    tail: int = Query(0),
):
    """单个会话的完整对话（含工具调用与工具结果），默认一页按时间正序。"""
    harness = await get_harness()
    page_size = max(1, min(int(page_size), 200))
    async with harness.storage.connect() as db:
        await db.execute("PRAGMA busy_timeout=15000")
        async with db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)) as cur:
            row = await cur.fetchone()
        if row is None:
            return fail("会话不存在", 404)
        session = dict(row)
        total = int(
            await _scalar(db, "SELECT COUNT(*) FROM messages WHERE session_id=?", (session_id,)) or 0
        )
        pages = max(1, (total + page_size - 1) // page_size)
        page = pages if tail else max(1, int(page))
        page = min(max(1, page), pages)
        offset = (page - 1) * page_size
        async with db.execute(
            "SELECT id, role, content, tool_name, tool_args, created_at FROM messages"
            " WHERE session_id=? ORDER BY rowid ASC LIMIT ? OFFSET ?",
            (session_id, page_size, offset),
        ) as cur:
            raw = await cur.fetchall()
    messages: list[dict[str, Any]] = []
    for item in raw:
        role = item["role"]
        content = redact_text(item["content"] or "")
        tool_args = redact_text(item["tool_args"] or "")
        record: dict[str, Any] = {
            "id": item["id"],
            "role": role,
            "created_at": item["created_at"],
        }
        if role == "tool":
            text, tool_ok = _parse_tool_result(content)
            record.update(
                {
                    "text": text,
                    "ok": tool_ok,
                    "tool_name": item["tool_name"] or "",
                    "arguments": _shorten(tool_args, 1200),
                }
            )
        elif role == "assistant":
            record["text"] = _shorten(content, 20000)
            record["tool_calls"] = _parse_tool_calls(tool_args)
        else:
            record["text"] = _shorten(content, 20000)
        messages.append(record)
    return ok(
        {
            "session": {
                key: session.get(key)
                for key in ("id", "title", "status", "provider", "model", "created_at", "updated_at", "hidden")
            },
            "messages": messages,
            "total": total,
            "page": page,
            "page_size": page_size,
            "pages": pages,
        }
    )


@router.post("/data/cleanup")
async def cleanup(body: dict = Body(...)):
    harness = await get_harness()
    dry_run = bool(body.get("dry_run", True))
    confirm = bool(body.get("confirm", False))
    selected = body.get("tables") or []
    per_table = body.get("per_table") or {}
    truncate = body.get("truncate") or []
    vacuum = bool(body.get("vacuum", False))
    if not dry_run and not confirm:
        return fail("删除数据需要确认", 400)
    if not isinstance(selected, list) or not isinstance(truncate, list) or not isinstance(per_table, dict):
        return fail("参数格式不正确", 400)
    try:
        base_days = int(body.get("keep_days")) if body.get("keep_days") not in (None, "") else 0
    except (TypeError, ValueError):
        return fail("保留天数必须是整数", 400)
    if base_days < 1 or base_days > 3650:
        return fail("保留天数需在 1-3650 之间", 400)
    if not selected:
        return fail("请选择要清理的数据表", 400)

    results: list[dict[str, Any]] = []
    total_deleted = 0
    now_dt = datetime.now()
    async with harness.storage.connect() as db:
        await db.execute("PRAGMA busy_timeout=30000")
        names = set(await _table_names(db))
        requested = [str(name) for name in selected]
        for name in requested:
            if not _NAME_RE.match(name) or name not in names:
                results.append({"table": name, "status": "error", "reason": "数据表不存在"})
                continue
            if name in _PROTECTED_TABLES:
                results.append({"table": name, "status": "skipped", "reason": "受保护的核心配置表"})
                continue
            columns = await _columns(db, name)
            time_column = _pick_time_column(columns)
            wipe = name in truncate
            days = 0
            # 正在运行的会话/执行记录不参与清理，避免删除活跃任务。
            guard = ""
            if name == "sessions":
                guard = " AND status NOT IN ('running','queued','waiting_input')"
            elif name == "runs":
                guard = " AND status <> 'running'"
            if not wipe:
                try:
                    days = int(per_table.get(name, base_days))
                except (TypeError, ValueError):
                    days = base_days
                if days < 1 or days > 3650:
                    results.append({"table": name, "status": "error", "reason": "保留天数需在 1-3650 之间"})
                    continue
                if not time_column:
                    results.append({"table": name, "status": "skipped", "reason": "没有时间列，无法按天删除"})
                    continue
            try:
                if wipe:
                    affected = int(await _scalar(db, f'SELECT COUNT(*) FROM "{name}" WHERE 1=1{guard}') or 0)
                    cutoff = ""
                    if not dry_run and affected:
                        await db.execute(f'DELETE FROM "{name}" WHERE 1=1{guard}')
                else:
                    cutoff = (now_dt - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
                    affected = int(
                        await _scalar(
                            db,
                            f'SELECT COUNT(*) FROM "{name}" WHERE "{time_column}" < ?{guard}',
                            (cutoff,),
                        )
                        or 0
                    )
                    if not dry_run and affected:
                        await db.execute(f'DELETE FROM "{name}" WHERE "{time_column}" < ?{guard}', (cutoff,))
                if not dry_run:
                    total_deleted += affected
                results.append(
                    {
                        "table": name,
                        "status": "truncate" if wipe else "ok",
                        "time_column": time_column,
                        "keep_days": 0 if wipe else days,
                        "cutoff": cutoff,
                        "deleted": affected,
                    }
                )
            except Exception as exc:
                results.append({"table": name, "status": "error", "reason": f"{type(exc).__name__}: {exc}"})
        if not dry_run:
            await db.commit()
            try:
                await db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except Exception:
                pass

    if not dry_run and base_days > 0:
        try:
            await harness.storage.set_setting("data_retention_days", str(base_days))
        except Exception:
            pass
    if not dry_run and vacuum:
        try:
            await harness.storage.vacuum()
        except Exception as exc:
            results.append({"table": "(vacuum)", "status": "error", "reason": f"{type(exc).__name__}: {exc}"})
    path = _db_path(harness)
    freelist = 0
    page_size = 0
    try:
        async with harness.storage.connect() as db:
            await db.execute("PRAGMA busy_timeout=15000")
            page_size = int(await _scalar(db, "PRAGMA page_size") or 0)
            freelist = int(await _scalar(db, "PRAGMA freelist_count") or 0)
    except Exception:
        pass
    return ok(
        {
            "dry_run": dry_run,
            "keep_days": base_days,
            "deleted": total_deleted,
            "results": results,
            "db_size": path.stat().st_size if path.exists() else 0,
            "freelist_count": freelist,
            "reclaimable_bytes": freelist * page_size,
            "vacuumed": bool(vacuum and not dry_run),
        }
    )


@router.post("/data/vacuum")
async def vacuum(body: dict | None = Body(default=None)):
    harness = await get_harness()
    payload = body or {}
    if not bool(payload.get("confirm", False)):
        return fail("回收空间需要确认", 400)
    try:
        await harness.storage.vacuum()
    except Exception as exc:
        return fail(f"回收空间失败: {type(exc).__name__}: {exc}", 500)
    path = _db_path(harness)
    return ok({"db_size": path.stat().st_size if path.exists() else 0})
