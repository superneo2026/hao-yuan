# api/extensions/knowledge.py
"""知识库系统：本地优先的文档库 + 检索 + AI 上下文注入。

设计目标：内核精简、能力对标一线知识库产品。

- 库（知识库/空间）：增删改查，支持描述与主题色
- 文档：增删改查、复制、置顶、标签、摘要、全文/按库检索
- 检索：jieba 分词 + 标题/标签/正文加权 + 短语加成 + 命中高亮片段
- AI：session 执行前若开启，会检索 top-k 片段注入系统上下文（见 core/runtime.py）
- 全部数据落在用户本机 SQLite，离线可用，无需向量模型。
"""
from __future__ import annotations

import html
import io
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any

import jieba
from fastapi import APIRouter, File, Form, UploadFile
from pydantic import BaseModel

from configs.configs import prefix
from core.harness import get_harness
from extensions.common import fail, ok

router = APIRouter(prefix=prefix, tags=["knowledge"])

MAX_DOC_CHARS = 400_000
MAX_FILE_BYTES = 20 * 1024 * 1024
CHUNK_SIZE = 420
CHUNK_OVERLAP = 80
SNIPPET_CHARS = 180
_TOKEN_RE = re.compile(r"\s+")
_WS_RE = re.compile(r"\s+")
_TAG_SPLIT_RE = re.compile(r"[,，、;；]")

SCHEMA = """
CREATE TABLE IF NOT EXISTS kb_bases (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    color TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kb_docs (
    id TEXT PRIMARY KEY,
    base_id TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    summary TEXT DEFAULT '',
    tags TEXT DEFAULT '',
    pinned INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_kb_docs_base ON kb_docs(base_id);
CREATE INDEX IF NOT EXISTS ix_kb_docs_updated ON kb_docs(updated_at);
"""

_READY: set[str] = set()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_name(value: str) -> str:
    return (value or "").strip()[:120]


def _clean_color(value: str) -> str:
    value = (value or "").strip()
    if re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        return value.lower()
    return ""


def _clean_tags(value: str | list[str] | None) -> str:
    if value is None:
        return ""
    raw = value if isinstance(value, list) else _TAG_SPLIT_RE.split(str(value))
    seen: list[str] = []
    for item in raw:
        tag = str(item).strip().strip("#")[:24]
        if tag and tag.lower() not in {t.lower() for t in seen}:
            seen.append(tag)
        if len(seen) >= 20:
            break
    return ", ".join(seen)


def _tags_list(value: str | None) -> list[str]:
    if not value:
        return []
    return [t.strip() for t in _TAG_SPLIT_RE.split(value) if t.strip()]


def _plain(text: str) -> str:
    """去掉常见 Markdown 标记，用于摘要与检索片段。"""
    text = text or ""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", text)
    text = re.sub(r"(?m)^\s{0,3}>\s?", "", text)
    text = re.sub(r"(?m)^\s{0,3}([-*+]|\d+[.)])\s+", "", text)
    text = re.sub(r"(\*\*|__|~~|\*)", "", text)
    return _WS_RE.sub(" ", text).strip()


def _summary(text: str, size: int = SNIPPET_CHARS) -> str:
    flat = _plain(text)
    return flat[:size] + ("…" if len(flat) > size else "")


def _chunks(text: str) -> list[str]:
    text = (text or "").strip()
    if not text:
        return []
    out, start = [], 0
    while start < len(text):
        out.append(text[start : start + CHUNK_SIZE])
        start += CHUNK_SIZE - CHUNK_OVERLAP
    return out


def _tokens(text: str) -> list[str]:
    out: list[str] = []
    for token in jieba.cut(text or ""):
        token = token.strip().lower()
        if token and not _TOKEN_RE.fullmatch(token):
            out.append(token)
    return out


def _unique_terms(tokens: list[str]) -> list[str]:
    seen: list[str] = []
    for token in tokens:
        if token and token not in seen:
            seen.append(token)
    return sorted(seen, key=len, reverse=True)


async def _add_columns(db, table: str, additions: dict[str, str]) -> None:
    try:
        async with db.execute(f"PRAGMA table_info({table})") as cursor:
            columns = {row[1] for row in await cursor.fetchall()}
    except Exception:
        return
    for name, ddl in additions.items():
        if name not in columns:
            try:
                await db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
            except Exception:
                # Another request may have added the column between the PRAGMA and ALTER.
                pass


async def _ensure(storage) -> None:
    key = str(getattr(storage, "db_path", "")) or "default"
    if key in _READY:
        return
    async with storage.connect() as db:
        await db.executescript(SCHEMA)
        await _add_columns(
            db,
            "kb_bases",
            {
                "description": "TEXT DEFAULT ''",
                "color": "TEXT DEFAULT ''",
                "updated_at": "TEXT DEFAULT ''",
            },
        )
        await _add_columns(
            db,
            "kb_docs",
            {
                "summary": "TEXT DEFAULT ''",
                "tags": "TEXT DEFAULT ''",
                "pinned": "INTEGER DEFAULT 0",
                "updated_at": "TEXT DEFAULT ''",
            },
        )
        await db.execute("UPDATE kb_bases SET updated_at=created_at WHERE updated_at IS NULL OR updated_at=''")
        await db.execute("UPDATE kb_docs SET updated_at=created_at WHERE updated_at IS NULL OR updated_at=''")
        await db.execute("UPDATE kb_docs SET summary=substr(content,1,180) WHERE summary IS NULL OR summary=''")
        await db.commit()
    _READY.add(key)


def _snippet(text: str, terms: list[str], query: str, size: int = SNIPPET_CHARS) -> str:
    """提取以命中词为中心的高亮片段（纯文本，前端负责 <mark>）。"""
    body = text or ""
    if not body.strip():
        return ""
    lower = body.lower()
    needle = (query or "").strip().lower()
    pos = lower.find(needle) if needle else -1
    if pos < 0:
        for term in terms:
            if len(term) < 2:
                continue
            pos = lower.find(term)
            if pos >= 0:
                break
    if pos < 0:
        return _summary(body, size)
    start = max(0, pos - size // 3)
    end = min(len(body), start + size)
    if end - start < size:
        start = max(0, end - size)
    piece = body[start:end].strip()
    flat = _plain(piece)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(body) else ""
    return f"{prefix}{flat}{suffix}"


def _score_text(title: str, content: str, tags: str, terms: list[str], query: str) -> float:
    title_l, content_l, tags_l = title.lower(), content.lower(), (tags or "").lower()
    score = 0.0
    matched = 0
    for term in terms:
        weight = max(1, min(len(term), 8))
        tc, cc, gc = title_l.count(term), content_l.count(term), tags_l.count(term)
        if tc or cc or gc:
            matched += 1
        score += tc * weight * 4.0
        score += min(cc, 16) * weight
        score += gc * weight * 2.5
    full = (query or "").strip().lower()
    if full:
        if full in title_l:
            score += 30
        if full in (tags or "").lower():
            score += 16
        if full in content_l:
            score += 12
    distinct = len(set(terms))
    if distinct:
        score *= 0.6 + 0.4 * matched / distinct
    return score


def _prefilter(terms: list[str]) -> tuple[str, list[Any]]:
    strong = [t for t in _unique_terms(terms) if len(t) >= 2][:6]
    if not strong:
        return "", []
    clause = " AND (" + " OR ".join(
        ["(d.title LIKE ? OR d.content LIKE ? OR d.tags LIKE ?)"] * len(strong)
    ) + ")"
    params: list[Any] = []
    for term in strong:
        like = f"%{term}%"
        params.extend([like, like, like])
    return clause, params


async def _fetch_docs(storage, base_ids: list[str] | None, terms: list[str] | None) -> list[dict[str, Any]]:
    clauses, params = [], []
    if base_ids:
        clauses.append("d.base_id IN (" + ",".join("?" for _ in base_ids) + ")")
        params.extend(base_ids)
    pre_clause, pre_params = _prefilter(terms or [])
    if pre_clause:
        clauses.append(pre_clause[len(" AND "):])
        params.extend(pre_params)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    sql = (
        "SELECT d.id, d.base_id, d.title, d.content, d.summary, d.tags, d.pinned,"
        " d.created_at, d.updated_at, b.name AS base_name"
        " FROM kb_docs d LEFT JOIN kb_bases b ON b.id=d.base_id" + where
    )
    async with storage.connect() as db:
        async with db.execute(sql, params) as cursor:
            return [dict(row) for row in await cursor.fetchall()]


def _rank_documents(rows: list[dict[str, Any]], query: str, terms: list[str]) -> list[dict[str, Any]]:
    ranked: list[dict[str, Any]] = []
    for row in rows:
        score = _score_text(row.get("title", ""), row.get("content", ""), row.get("tags", ""), terms, query)
        if score <= 0:
            continue
        ranked.append(
            {
                "id": row["id"],
                "base_id": row["base_id"],
                "base_name": row.get("base_name") or "",
                "title": row.get("title") or "未命名文档",
                "snippet": _snippet(row.get("content", ""), terms, query),
                "tags": _tags_list(row.get("tags")),
                "pinned": bool(row.get("pinned")),
                "score": round(score, 2),
                "created_at": row.get("created_at", ""),
                "updated_at": row.get("updated_at") or row.get("created_at", ""),
            }
        )
    ranked.sort(key=lambda item: (item["pinned"], item["score"], item["updated_at"]), reverse=True)
    return ranked


async def search_documents(
    query: str, base_ids: list[str] | None = None, limit: int = 20
) -> tuple[list[dict[str, Any]], list[str], int, int]:
    query = (query or "").strip()
    if not query:
        return [], [], 0, 0
    started = time.perf_counter()
    harness = await get_harness()
    storage = harness.storage
    await _ensure(storage)
    terms = _tokens(query)
    if not terms:
        return [], [], 0, 0
    rows = await _fetch_docs(storage, base_ids, terms)
    ranked = _rank_documents(rows, query, terms)
    took_ms = int((time.perf_counter() - started) * 1000)
    return ranked[: max(1, limit)], _unique_terms(terms), took_ms, len(ranked)


async def retrieve(query: str, base_ids: list[str] | None = None, top_k: int = 4) -> list[dict[str, Any]]:
    """AI 上下文检索：返回最相关的若干片段（title/text/score）。"""
    query = (query or "").strip()
    if not query:
        return []
    harness = await get_harness()
    storage = harness.storage
    await _ensure(storage)
    terms = _tokens(query)
    if not terms:
        return []
    rows = await _fetch_docs(storage, base_ids, terms)
    scored: list[tuple[float, str, str]] = []
    for row in rows:
        title_l = (row.get("title") or "").lower()
        tags_l = (row.get("tags") or "").lower()
        for chunk in _chunks(row.get("content", "")):
            chunk_l = chunk.lower()
            score = 0.0
            matched = 0
            for term in terms:
                weight = max(1, min(len(term), 8))
                cc, tc, gc = chunk_l.count(term), title_l.count(term), tags_l.count(term)
                if cc or tc or gc:
                    matched += 1
                score += cc * weight + tc * weight * 2 + gc * weight
            if score <= 0:
                continue
            full = query.lower()
            if full in chunk_l:
                score += 20
            distinct = len(set(terms))
            if distinct:
                score *= 0.7 + 0.3 * matched / distinct
            if row.get("pinned"):
                score += 0.5
            scored.append((score, row.get("title") or "未命名文档", _snippet(chunk, terms, query, 320)))
    scored.sort(key=lambda item: item[0], reverse=True)
    return [{"title": title, "text": text, "score": round(score, 2)} for score, title, text in scored[:top_k]]


def format_context(hits: list[dict[str, Any]]) -> str:
    lines = ["# 知识库检索结果", "请优先依据以下资料作答；引用时注明来源标题，资料不足时如实说明。"]
    for index, hit in enumerate(hits, 1):
        lines.append(f"[{index}] 《{hit['title']}》\n{hit['text']}")
    return "\n\n".join(lines)


def _extract_text(filename: str, data: bytes) -> tuple[str | None, str | None]:
    """把常见文档格式转成纯文本；缺少可选依赖时给出友好提示。"""
    low = (filename or "").lower()
    if low.endswith(".pdf"):
        try:
            from pypdf import PdfReader  # type: ignore
        except Exception:
            return None, "解析 PDF 需要安装 pypdf（pip install pypdf），或先转成文本再上传"
        try:
            reader = PdfReader(io.BytesIO(data))
            return "\n".join((page.extract_text() or "") for page in reader.pages), None
        except Exception as exc:
            return None, f"PDF 解析失败：{exc}"
    if low.endswith(".docx"):
        try:
            import docx  # type: ignore
        except Exception:
            return None, "解析 Word 需要安装 python-docx（pip install python-docx），或先转成文本再上传"
        try:
            document = docx.Document(io.BytesIO(data))
            return "\n".join(p.text for p in document.paragraphs), None
        except Exception as exc:
            return None, f"Word 解析失败：{exc}"
    if low.endswith(".doc"):
        return None, "暂不支持旧版 .doc，请另存为 .docx 或纯文本后再上传"
    if low.endswith((".html", ".htm")):
        try:
            raw = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                raw = data.decode("gb18030")
            except UnicodeDecodeError:
                return None, "文件编码无法识别，请使用 UTF-8"
        cleaned = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
        return html.unescape(re.sub(r"<[^>]+>", " ", cleaned)), None
    for encoding in ("utf-8-sig", "gb18030", "latin-1"):
        try:
            return data.decode(encoding), None
        except UnicodeDecodeError:
            continue
    return None, "文件需为 UTF-8 / GB18030 纯文本"


async def _get_base(storage, base_id: str) -> dict[str, Any] | None:
    async with storage.connect() as db:
        async with db.execute(
            "SELECT id, name, description, color, created_at, updated_at FROM kb_bases WHERE id=?",
            (base_id,),
        ) as cursor:
            row = await cursor.fetchone()
    return dict(row) if row else None


async def _touch_base(storage, base_id: str) -> None:
    async with storage.connect() as db:
        await db.execute("UPDATE kb_bases SET updated_at=? WHERE id=?", (_now(), base_id))
        await db.commit()


def _base_out(row: dict[str, Any], count: int = 0) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row.get("name") or "未命名知识库",
        "description": row.get("description") or "",
        "color": row.get("color") or "",
        "doc_count": int(count),
        "created_at": row.get("created_at", ""),
        "updated_at": row.get("updated_at") or row.get("created_at", ""),
    }


class BaseBody(BaseModel):
    name: str = ""
    description: str = ""
    color: str = ""


class BaseUpdateBody(BaseModel):
    name: str | None = None
    description: str | None = None
    color: str | None = None


class ConfigBody(BaseModel):
    enabled: bool = False
    base_ids: list[str] = []


class SearchBody(BaseModel):
    query: str = ""
    base_ids: list[str] = []
    limit: int = 20


class DocTextBody(BaseModel):
    title: str = ""
    content: str = ""
    tags: str | list[str] | None = None
    pinned: bool = False


class DocUpdateBody(BaseModel):
    title: str | None = None
    content: str | None = None
    base_id: str | None = None
    tags: str | list[str] | None = None
    pinned: bool | None = None


@router.get("/knowledge/config")
async def get_config():
    harness = await get_harness()
    enabled = (await harness.storage.get_setting("kb_enabled", "0")) == "1"
    raw = await harness.storage.get_setting("kb_base_ids", "")
    return ok({"enabled": enabled, "base_ids": [b for b in raw.split(",") if b]})


@router.post("/knowledge/config")
async def set_config(body: ConfigBody):
    harness = await get_harness()
    await harness.storage.set_setting("kb_enabled", "1" if body.enabled else "0")
    await harness.storage.set_setting("kb_base_ids", ",".join(body.base_ids or []))
    return ok({"enabled": body.enabled, "base_ids": body.base_ids})


@router.get("/knowledge/stats")
async def get_stats():
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute("SELECT count(*) AS n FROM kb_bases") as cursor:
            bases = int((await cursor.fetchone())[0])
        async with db.execute(
            "SELECT count(*) AS n, COALESCE(sum(length(content)), 0) AS chars,"
            " COALESCE(sum(pinned), 0) AS pinned FROM kb_docs"
        ) as cursor:
            row = await cursor.fetchone()
        docs, chars, pinned = int(row[0]), int(row[1]), int(row[2])
        async with db.execute(
            "SELECT d.id, d.base_id, d.title, d.summary, d.tags, d.pinned, d.updated_at, d.created_at,"
            " b.name AS base_name FROM kb_docs d LEFT JOIN kb_bases b ON b.id=d.base_id"
            " ORDER BY d.pinned DESC, d.updated_at DESC LIMIT 8"
        ) as cursor:
            recent = [dict(r) for r in await cursor.fetchall()]
        async with db.execute(
            "SELECT b.id, b.name, b.color, count(d.id) AS doc_count"
            " FROM kb_bases b LEFT JOIN kb_docs d ON d.base_id=b.id"
            " GROUP BY b.id ORDER BY doc_count DESC, b.updated_at DESC LIMIT 6"
        ) as cursor:
            top_bases = [dict(r) for r in await cursor.fetchall()]
    for item in recent:
        item["tags"] = _tags_list(item.get("tags"))
        item["pinned"] = bool(item.get("pinned"))
        item["summary"] = item.get("summary") or _summary("")
    return ok(
        {
            "bases": bases,
            "docs": docs,
            "chars": chars,
            "pinned": pinned,
            "recent": recent,
            "top_bases": top_bases,
        }
    )


@router.get("/knowledge/bases")
async def list_bases():
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT id, name, description, color, created_at, updated_at FROM kb_bases"
            " ORDER BY updated_at DESC, created_at DESC"
        ) as cursor:
            bases = [dict(row) for row in await cursor.fetchall()]
        async with db.execute("SELECT base_id, count(*) AS n FROM kb_docs GROUP BY base_id") as cursor:
            counts = {row["base_id"]: int(row["n"]) for row in await cursor.fetchall()}
    return ok({"total": len(bases), "bases": [_base_out(base, counts.get(base["id"], 0)) for base in bases]})


@router.post("/knowledge/bases")
async def create_base(body: BaseBody):
    name = _clean_name(body.name)
    if not name:
        return fail("名称不能为空", 400)
    harness = await get_harness()
    await _ensure(harness.storage)
    base_id = "kb_" + uuid.uuid4().hex[:12]
    now = _now()
    async with harness.storage.connect() as db:
        await db.execute(
            "INSERT INTO kb_bases(id, name, description, color, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (base_id, name, (body.description or "").strip()[:300], _clean_color(body.color), now, now),
        )
        await db.commit()
    return ok(
        {"id": base_id, "name": name, "description": body.description or "", "color": _clean_color(body.color), "doc_count": 0},
        "已创建知识库",
    )


@router.put("/knowledge/bases/{base_id}")
async def update_base(base_id: str, body: BaseUpdateBody):
    harness = await get_harness()
    await _ensure(harness.storage)
    base = await _get_base(harness.storage, base_id)
    if not base:
        return fail("知识库不存在", 404)
    name = base["name"] if body.name is None else _clean_name(body.name)
    if not name:
        return fail("名称不能为空", 400)
    description = base.get("description", "") if body.description is None else body.description.strip()[:300]
    color = base.get("color", "") if body.color is None else _clean_color(body.color)
    async with harness.storage.connect() as db:
        await db.execute(
            "UPDATE kb_bases SET name=?, description=?, color=?, updated_at=? WHERE id=?",
            (name, description, color, _now(), base_id),
        )
        await db.commit()
    return ok({"id": base_id, "name": name, "description": description, "color": color}, "已保存")


@router.delete("/knowledge/bases/{base_id}")
async def delete_base(base_id: str):
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        await db.execute("DELETE FROM kb_docs WHERE base_id=?", (base_id,))
        await db.execute("DELETE FROM kb_bases WHERE id=?", (base_id,))
        await db.commit()
    raw = await harness.storage.get_setting("kb_base_ids", "")
    kept = [b for b in raw.split(",") if b and b != base_id]
    await harness.storage.set_setting("kb_base_ids", ",".join(kept))
    return ok({"id": base_id}, "已删除")


@router.get("/knowledge/bases/{base_id}/docs")
async def list_docs(base_id: str, q: str = "", limit: int = 200, offset: int = 0):
    harness = await get_harness()
    await _ensure(harness.storage)
    clauses = ["base_id=?"]
    params: list[Any] = [base_id]
    query = (q or "").strip()
    if query:
        like = f"%{query}%"
        clauses.append("(title LIKE ? OR content LIKE ? OR tags LIKE ?)")
        params.extend([like, like, like])
    where = " WHERE " + " AND ".join(clauses)
    limit = max(1, min(int(limit or 200), 1000))
    offset = max(0, int(offset or 0))
    async with harness.storage.connect() as db:
        async with db.execute(f"SELECT count(*) AS n FROM kb_docs{where}", params) as cursor:
            total = int((await cursor.fetchone())[0])
        async with db.execute(
            "SELECT id, title, summary, tags, pinned, length(content) AS size, created_at, updated_at"
            f" FROM kb_docs{where} ORDER BY pinned DESC, updated_at DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ) as cursor:
            items = [dict(row) for row in await cursor.fetchall()]
    for item in items:
        item["tags"] = _tags_list(item.get("tags"))
        item["pinned"] = bool(item.get("pinned"))
        item["summary"] = item.get("summary") or _summary("")
    return ok({"total": total, "docs": items})


@router.get("/knowledge/docs/{doc_id}")
async def get_doc(doc_id: str):
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT d.id, d.base_id, d.title, d.content, d.summary, d.tags, d.pinned,"
            " d.created_at, d.updated_at, b.name AS base_name"
            " FROM kb_docs d LEFT JOIN kb_bases b ON b.id=d.base_id WHERE d.id=?",
            (doc_id,),
        ) as cursor:
            row = await cursor.fetchone()
    if not row:
        return fail("文档不存在", 404)
    doc = dict(row)
    doc["tags"] = _tags_list(doc.get("tags"))
    doc["pinned"] = bool(doc.get("pinned"))
    doc["base_name"] = doc.get("base_name") or ""
    return ok(doc)


async def _create_doc(base_id: str, title: str, content: str, tags: str | list[str] | None = None, pinned: bool = False):
    content = (content or "")[:MAX_DOC_CHARS]
    if not content.strip():
        return None, "内容不能为空"
    harness = await get_harness()
    await _ensure(harness.storage)
    if not await _get_base(harness.storage, base_id):
        return None, "知识库不存在"
    doc_id = "doc_" + uuid.uuid4().hex[:12]
    now = _now()
    clean_title = (title or "").strip()[:200] or _summary(content, 40) or "未命名文档"
    async with harness.storage.connect() as db:
        await db.execute(
            "INSERT INTO kb_docs(id, base_id, title, content, summary, tags, pinned, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (
                doc_id,
                base_id,
                clean_title,
                content,
                _summary(content),
                _clean_tags(tags),
                1 if pinned else 0,
                now,
                now,
            ),
        )
        await db.execute("UPDATE kb_bases SET updated_at=? WHERE id=?", (now, base_id))
        await db.commit()
    return {"id": doc_id, "title": clean_title, "size": len(content)}, None


@router.post("/knowledge/bases/{base_id}/docs/text")
async def add_doc_text(base_id: str, body: DocTextBody):
    doc, error = await _create_doc(base_id, body.title, body.content, body.tags, body.pinned)
    if not doc:
        return fail(error or "入库失败", 400)
    return ok(doc, "已入库")


@router.post("/knowledge/bases/{base_id}/docs")
async def add_doc_file(base_id: str, file: UploadFile = File(...), title: str = Form("")):
    data = await file.read(MAX_FILE_BYTES + 1)
    if not data:
        return fail("文件为空", 400)
    if len(data) > MAX_FILE_BYTES:
        return fail("文件过大（上限 20MB）", 400)
    text, error = _extract_text(file.filename or "", data)
    if text is None:
        return fail(error or "无法解析文件", 400)
    doc, create_error = await _create_doc(base_id, title or (file.filename or "文档"), text)
    if not doc:
        return fail(create_error or "入库失败", 400)
    return ok(doc, "已入库")


@router.put("/knowledge/docs/{doc_id}")
async def update_doc(doc_id: str, body: DocUpdateBody):
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute("SELECT * FROM kb_docs WHERE id=?", (doc_id,)) as cursor:
            row = await cursor.fetchone()
    if not row:
        return fail("文档不存在", 404)
    doc = dict(row)
    base_id = doc["base_id"]
    if body.base_id is not None and body.base_id != base_id:
        if not await _get_base(harness.storage, body.base_id):
            return fail("目标知识库不存在", 400)
        base_id = body.base_id
    content = doc["content"] if body.content is None else body.content[:MAX_DOC_CHARS]
    if not content.strip():
        return fail("内容不能为空", 400)
    title = doc["title"] if body.title is None else ((body.title or "").strip()[:200] or "未命名文档")
    tags = doc.get("tags", "") if body.tags is None else _clean_tags(body.tags)
    pinned = int(doc.get("pinned") or 0) if body.pinned is None else (1 if body.pinned else 0)
    now = _now()
    async with harness.storage.connect() as db:
        await db.execute(
            "UPDATE kb_docs SET base_id=?, title=?, content=?, summary=?, tags=?, pinned=?, updated_at=? WHERE id=?",
            (base_id, title, content, _summary(content), tags, pinned, now, doc_id),
        )
        await db.execute("UPDATE kb_bases SET updated_at=? WHERE id=?", (now, base_id))
        await db.commit()
    return ok({"id": doc_id, "base_id": base_id, "title": title, "size": len(content)}, "已保存")


@router.post("/knowledge/docs/{doc_id}/duplicate")
async def duplicate_doc(doc_id: str):
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute("SELECT * FROM kb_docs WHERE id=?", (doc_id,)) as cursor:
            row = await cursor.fetchone()
    if not row:
        return fail("文档不存在", 404)
    doc = dict(row)
    new_id = "doc_" + uuid.uuid4().hex[:12]
    now = _now()
    async with harness.storage.connect() as db:
        await db.execute(
            "INSERT INTO kb_docs(id, base_id, title, content, summary, tags, pinned, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (
                new_id,
                doc["base_id"],
                f"{doc['title']}（副本）"[:200],
                doc["content"],
                doc.get("summary", ""),
                doc.get("tags", ""),
                0,
                now,
                now,
            ),
        )
        await db.execute("UPDATE kb_bases SET updated_at=? WHERE id=?", (now, doc["base_id"]))
        await db.commit()
    return ok({"id": new_id, "title": doc["title"]}, "已复制")


@router.delete("/knowledge/docs/{doc_id}")
async def delete_doc(doc_id: str):
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute("SELECT base_id FROM kb_docs WHERE id=?", (doc_id,)) as cursor:
            row = await cursor.fetchone()
        await db.execute("DELETE FROM kb_docs WHERE id=?", (doc_id,))
        await db.commit()
    if row:
        await _touch_base(harness.storage, row["base_id"])
    return ok({"id": doc_id}, "已删除")


@router.post("/knowledge/search")
async def search(body: SearchBody):
    hits, terms, took_ms, total = await search_documents(body.query, body.base_ids or None, limit=body.limit)
    return ok({"total": total, "hits": hits, "terms": terms, "took_ms": took_ms})
