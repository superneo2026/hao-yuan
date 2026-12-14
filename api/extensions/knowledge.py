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
from urllib.parse import quote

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
CREATE TABLE IF NOT EXISTS kb_folders (
    id TEXT PRIMARY KEY,
    base_id TEXT NOT NULL,
    parent_id TEXT DEFAULT '',
    name TEXT NOT NULL,
    sort INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kb_docs (
    id TEXT PRIMARY KEY,
    base_id TEXT NOT NULL,
    folder_id TEXT DEFAULT '',
    parent_doc_id TEXT DEFAULT '',
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    summary TEXT DEFAULT '',
    tags TEXT DEFAULT '',
    pinned INTEGER DEFAULT 0,
    starred INTEGER DEFAULT 0,
    views INTEGER DEFAULT 0,
    viewed_at TEXT DEFAULT '',
    sort INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kb_doc_versions (
    id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL,
    title TEXT DEFAULT '',
    content TEXT DEFAULT '',
    tags TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_kb_folders_base ON kb_folders(base_id);
CREATE INDEX IF NOT EXISTS ix_kb_docs_base ON kb_docs(base_id);
CREATE INDEX IF NOT EXISTS ix_kb_versions_doc ON kb_doc_versions(doc_id);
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
                "folder_id": "TEXT DEFAULT ''",
                "parent_doc_id": "TEXT DEFAULT ''",
                "summary": "TEXT DEFAULT ''",
                "tags": "TEXT DEFAULT ''",
                "pinned": "INTEGER DEFAULT 0",
                "starred": "INTEGER DEFAULT 0",
                "views": "INTEGER DEFAULT 0",
                "viewed_at": "TEXT DEFAULT ''",
                "sort": "INTEGER DEFAULT 0",
                "updated_at": "TEXT DEFAULT ''",
            },
        )
        try:
            await db.execute("CREATE INDEX IF NOT EXISTS ix_kb_docs_folder ON kb_docs(folder_id)")
        except Exception:
            pass
        try:
            await db.execute("CREATE INDEX IF NOT EXISTS ix_kb_docs_updated ON kb_docs(updated_at)")
        except Exception:
            pass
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


DOC_CONTEXT_BUDGET = 24_000
DOC_CONTEXT_MIN = 1_500
DOC_CONTEXT_MAX_PER_DOC = 12_000


async def load_docs_for_context(
    doc_ids: list[str] | None, budget: int = DOC_CONTEXT_BUDGET
) -> list[dict[str, Any]]:
    """按文档 id 读取标题与正文，用于聊天中 # 显式引用（按预算截断）。"""
    ids = [str(item).strip() for item in (doc_ids or []) if str(item).strip()]
    if not ids:
        return []
    harness = await get_harness()
    storage = harness.storage
    await _ensure(storage)
    placeholders = ",".join("?" for _ in ids)
    async with storage.connect() as db:
        async with db.execute(
            "SELECT d.id, d.title, d.content, d.summary, d.tags, b.name AS base_name"
            f" FROM kb_docs d LEFT JOIN kb_bases b ON b.id=d.base_id WHERE d.id IN ({placeholders})",
            ids,
        ) as cursor:
            rows = [dict(row) for row in await cursor.fetchall()]
    by_id = {row["id"]: row for row in rows}
    ordered = [by_id[item] for item in ids if item in by_id]
    if not ordered:
        return []
    share = min(DOC_CONTEXT_MAX_PER_DOC, max(DOC_CONTEXT_MIN, int((budget or DOC_CONTEXT_BUDGET) / len(ordered))))
    out = []
    for row in ordered:
        content = row.get("content") or ""
        truncated = len(content) > share
        if truncated:
            content = content[:share].rstrip() + "\n…（内容过长，已截断）"
        out.append(
            {
                "id": row["id"],
                "title": row.get("title") or "未命名文档",
                "base_name": row.get("base_name") or "",
                "tags": _tags_list(row.get("tags") or ""),
                "content": content,
                "truncated": truncated,
            }
        )
    return out


def format_explicit_docs(docs: list[dict[str, Any]]) -> str:
    if not docs:
        return ""
    lines = [
        "# 用户显式引用的资料",
        "请优先依据以下资料作答；引用时注明来源标题，资料不足时如实说明，不要编造资料中没有的内容。",
    ]
    for index, doc in enumerate(docs, 1):
        meta = " / ".join(
            part for part in [doc.get("base_name") or "", ",".join(doc.get("tags") or [])] if part
        )
        head = f"[{index}] 《{doc.get('title') or '未命名文档'}》"
        if meta:
            head += f"（{meta}）"
        lines.append(head + "\n" + (doc.get("content") or ""))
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


async def _get_folder(storage, folder_id: str, base_id: str | None = None) -> dict[str, Any] | None:
    if not folder_id:
        return None
    sql = "SELECT id, base_id, parent_id, name, sort, created_at, updated_at FROM kb_folders WHERE id=?"
    params: list[Any] = [folder_id]
    if base_id is not None:
        sql += " AND base_id=?"
        params.append(base_id)
    async with storage.connect() as db:
        async with db.execute(sql, params) as cursor:
            row = await cursor.fetchone()
    return dict(row) if row else None


async def _touch_base(storage, base_id: str) -> None:
    async with storage.connect() as db:
        await db.execute("UPDATE kb_bases SET updated_at=? WHERE id=?", (_now(), base_id))
        await db.commit()


async def _folder_would_cycle(storage, folder_id: str, base_id: str, parent_id: str) -> bool:
    """判断把 folder 挂到 parent 下是否会形成环。"""
    if not parent_id:
        return False
    if parent_id == folder_id:
        return True
    async with storage.connect() as db:
        async with db.execute(
            "SELECT id, parent_id FROM kb_folders WHERE base_id=?", (base_id,)
        ) as cursor:
            rows = await cursor.fetchall()
    parents = {row["id"]: (row["parent_id"] or "") for row in rows}
    seen: set[str] = set()
    current = parent_id
    while current and current not in seen:
        if current == folder_id:
            return True
        seen.add(current)
        current = parents.get(current, "")
    return False


async def _doc_would_cycle(storage, doc_id: str, base_id: str, parent_doc_id: str) -> bool:
    """判断把文档挂到另一个文档下是否会形成环。"""
    if not parent_doc_id:
        return False
    if parent_doc_id == doc_id:
        return True
    async with storage.connect() as db:
        async with db.execute(
            "SELECT id, parent_doc_id FROM kb_docs WHERE base_id=?", (base_id,)
        ) as cursor:
            rows = await cursor.fetchall()
    parents = {row["id"]: (row["parent_doc_id"] or "") for row in rows}
    seen: set[str] = set()
    current = parent_doc_id
    while current and current not in seen:
        if current == doc_id:
            return True
        seen.add(current)
        current = parents.get(current, "")
    return False


async def _update_subtree_folder(storage, root_doc_id: str, base_id: str, folder_id: str) -> None:
    """文档移动到新容器后，同步其全部子文档的 folder_id。"""
    async with storage.connect() as db:
        async with db.execute(
            "SELECT id, parent_doc_id FROM kb_docs WHERE base_id=?", (base_id,)
        ) as cursor:
            rows = await cursor.fetchall()
    children: dict[str, list[str]] = {}
    for row in rows:
        children.setdefault(row["parent_doc_id"] or "", []).append(row["id"])
    stack = [root_doc_id]
    seen: set[str] = set()
    descendants: list[str] = []
    while stack:
        current = stack.pop()
        for child in children.get(current, []):
            if child in seen:
                continue
            seen.add(child)
            descendants.append(child)
            stack.append(child)
    if not descendants:
        return
    async with storage.connect() as db:
        for child_id in descendants:
            await db.execute("UPDATE kb_docs SET folder_id=? WHERE id=?", (folder_id, child_id))
        await db.commit()


async def _snapshot(storage, doc: dict[str, Any], keep: int = 30) -> None:
    """保存文档当前内容为历史版本，并裁剪过旧记录。"""
    if not (doc.get("content") or "").strip():
        return
    async with storage.connect() as db:
        async with db.execute(
            "SELECT content FROM kb_doc_versions WHERE doc_id=? ORDER BY created_at DESC LIMIT 1",
            (doc["id"],),
        ) as cursor:
            latest = await cursor.fetchone()
        if latest and (latest["content"] or "") == (doc.get("content") or ""):
            return
    version_id = "ver_" + uuid.uuid4().hex[:12]
    async with storage.connect() as db:
        await db.execute(
            "INSERT INTO kb_doc_versions(id, doc_id, title, content, tags, created_at) VALUES (?,?,?,?,?,?)",
            (
                version_id,
                doc["id"],
                doc.get("title", ""),
                doc.get("content", ""),
                doc.get("tags", ""),
                _now(),
            ),
        )
        await db.execute(
            "DELETE FROM kb_doc_versions WHERE doc_id=? AND id NOT IN ("
            " SELECT id FROM kb_doc_versions WHERE doc_id=? ORDER BY created_at DESC LIMIT ?)",
            (doc["id"], doc["id"], keep),
        )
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
    starred: bool = False
    folder_id: str = ""
    parent_doc_id: str = ""


class DocUpdateBody(BaseModel):
    title: str | None = None
    content: str | None = None
    base_id: str | None = None
    tags: str | list[str] | None = None
    pinned: bool | None = None
    starred: bool | None = None
    folder_id: str | None = None


class FolderBody(BaseModel):
    name: str = ""
    parent_id: str = ""


class FolderUpdateBody(BaseModel):
    name: str | None = None
    parent_id: str | None = None


class MoveBody(BaseModel):
    kind: str = "doc"  # doc | folder
    id: str = ""
    base_id: str = ""
    parent_id: str = ""  # 目标文件夹（doc）或父文件夹（folder）
    parent_doc_id: str = ""  # 目标父文档（doc 嵌套为子文档时使用）
    position: int = -1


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
        async with db.execute("SELECT count(*) AS n FROM kb_folders") as cursor:
            folders = int((await cursor.fetchone())[0])
        async with db.execute(
            "SELECT count(*) AS n, COALESCE(sum(length(content)), 0) AS chars,"
            " COALESCE(sum(pinned), 0) AS pinned, COALESCE(sum(starred), 0) AS starred,"
            " COALESCE(sum(views), 0) AS views FROM kb_docs"
        ) as cursor:
            row = await cursor.fetchone()
        docs, chars, pinned, starred, views = (
            int(row[0]),
            int(row[1]),
            int(row[2]),
            int(row[3]),
            int(row[4]),
        )
        async with db.execute(
            "SELECT d.id, d.base_id, d.title, d.summary, d.tags, d.pinned, d.starred, d.views,"
            " d.updated_at, d.created_at, b.name AS base_name"
            " FROM kb_docs d LEFT JOIN kb_bases b ON b.id=d.base_id"
            " ORDER BY d.pinned DESC, d.updated_at DESC LIMIT 8"
        ) as cursor:
            recent = [dict(r) for r in await cursor.fetchall()]
        async with db.execute(
            "SELECT d.id, d.base_id, d.title, d.summary, d.tags, d.pinned, d.starred, d.views,"
            " d.updated_at, d.created_at, b.name AS base_name"
            " FROM kb_docs d LEFT JOIN kb_bases b ON b.id=d.base_id"
            " WHERE d.starred=1 ORDER BY d.updated_at DESC LIMIT 8"
        ) as cursor:
            favorites = [dict(r) for r in await cursor.fetchall()]
        async with db.execute(
            "SELECT d.id, d.base_id, d.title, d.summary, d.tags, d.pinned, d.starred, d.views,"
            " d.viewed_at, d.updated_at, b.name AS base_name"
            " FROM kb_docs d LEFT JOIN kb_bases b ON b.id=d.base_id"
            " WHERE d.viewed_at<>'' ORDER BY d.viewed_at DESC LIMIT 8"
        ) as cursor:
            viewed = [dict(r) for r in await cursor.fetchall()]
        async with db.execute(
            "SELECT b.id, b.name, b.color, count(d.id) AS doc_count"
            " FROM kb_bases b LEFT JOIN kb_docs d ON d.base_id=b.id"
            " GROUP BY b.id ORDER BY doc_count DESC, b.updated_at DESC LIMIT 6"
        ) as cursor:
            top_bases = [dict(r) for r in await cursor.fetchall()]
        async with db.execute("SELECT tags FROM kb_docs WHERE tags<>''") as cursor:
            tag_rows = await cursor.fetchall()
    tag_counts: dict[str, int] = {}
    for tag_row in tag_rows:
        for tag in _tags_list(tag_row["tags"]):
            tag_counts[tag] = tag_counts.get(tag, 0) + 1
    tags = [
        {"name": name, "count": count}
        for name, count in sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:24]
    ]
    for group in (recent, favorites, viewed):
        for item in group:
            item["tags"] = _tags_list(item.get("tags"))
            item["pinned"] = bool(item.get("pinned"))
            item["starred"] = bool(item.get("starred"))
            item["summary"] = item.get("summary") or _summary("")
    return ok(
        {
            "bases": bases,
            "folders": folders,
            "docs": docs,
            "chars": chars,
            "pinned": pinned,
            "starred": starred,
            "views": views,
            "recent": recent,
            "favorites": favorites,
            "viewed": viewed,
            "top_bases": top_bases,
            "tags": tags,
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


@router.get("/knowledge/bases/{base_id}/folders")
async def list_folders(base_id: str):
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT id, base_id, parent_id, name, sort, created_at, updated_at"
            " FROM kb_folders WHERE base_id=? ORDER BY sort ASC, name ASC",
            (base_id,),
        ) as cursor:
            folders = [dict(row) for row in await cursor.fetchall()]
        async with db.execute(
            "SELECT folder_id, count(*) AS n FROM kb_docs WHERE base_id=? GROUP BY folder_id",
            (base_id,),
        ) as cursor:
            counts = {row["folder_id"] or "": int(row["n"]) for row in await cursor.fetchall()}
    for folder in folders:
        folder["doc_count"] = counts.get(folder["id"], 0)
    return ok({"total": len(folders), "folders": folders})


@router.post("/knowledge/bases/{base_id}/folders")
async def create_folder(base_id: str, body: FolderBody):
    name = _clean_name(body.name)
    if not name:
        return fail("文件夹名称不能为空", 400)
    harness = await get_harness()
    await _ensure(harness.storage)
    if not await _get_base(harness.storage, base_id):
        return fail("知识库不存在", 404)
    parent_id = (body.parent_id or "").strip()
    if parent_id and not await _get_folder(harness.storage, parent_id, base_id):
        parent_id = ""
    folder_id = "fld_" + uuid.uuid4().hex[:12]
    now = _now()
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT COALESCE(MAX(sort), -1) + 1 AS n FROM kb_folders WHERE base_id=? AND parent_id=?",
            (base_id, parent_id),
        ) as cursor:
            next_sort = int((await cursor.fetchone())[0] or 0)
        await db.execute(
            "INSERT INTO kb_folders(id, base_id, parent_id, name, sort, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (folder_id, base_id, parent_id, name, next_sort, now, now),
        )
        await db.commit()
    return ok({"id": folder_id, "base_id": base_id, "parent_id": parent_id, "name": name, "doc_count": 0}, "已创建文件夹")


@router.put("/knowledge/folders/{folder_id}")
async def update_folder(folder_id: str, body: FolderUpdateBody):
    harness = await get_harness()
    await _ensure(harness.storage)
    folder = await _get_folder(harness.storage, folder_id)
    if not folder:
        return fail("文件夹不存在", 404)
    name = folder["name"] if body.name is None else _clean_name(body.name)
    if not name:
        return fail("文件夹名称不能为空", 400)
    parent_id = folder.get("parent_id", "") if body.parent_id is None else (body.parent_id or "").strip()
    if parent_id:
        if parent_id == folder_id:
            return fail("不能把文件夹移动到自身", 400)
        target = await _get_folder(harness.storage, parent_id, folder["base_id"])
        if not target:
            parent_id = ""
    async with harness.storage.connect() as db:
        await db.execute(
            "UPDATE kb_folders SET name=?, parent_id=?, updated_at=? WHERE id=?",
            (name, parent_id, _now(), folder_id),
        )
        await db.commit()
    return ok({"id": folder_id, "name": name, "parent_id": parent_id}, "已保存")


@router.delete("/knowledge/folders/{folder_id}")
async def delete_folder(folder_id: str):
    harness = await get_harness()
    await _ensure(harness.storage)
    folder = await _get_folder(harness.storage, folder_id)
    if not folder:
        return fail("文件夹不存在", 404)
    async with harness.storage.connect() as db:
        await db.execute("UPDATE kb_docs SET folder_id='' WHERE folder_id=?", (folder_id,))
        await db.execute("UPDATE kb_folders SET parent_id='' WHERE parent_id=?", (folder_id,))
        await db.execute("DELETE FROM kb_folders WHERE id=?", (folder_id,))
        await db.commit()
    return ok({"id": folder_id}, "已删除文件夹（文档已移到根目录）")


@router.post("/knowledge/move")
async def move_node(body: MoveBody):
    """拖拽移动 / 排序：文档或文件夹可在同一知识库内跨层级拖动。"""
    kind = (body.kind or "").strip()
    node_id = (body.id or "").strip()
    if kind not in {"doc", "folder"} or not node_id:
        return fail("参数不完整", 400)
    harness = await get_harness()
    await _ensure(harness.storage)
    storage = harness.storage

    if kind == "doc":
        async with storage.connect() as db:
            async with db.execute(
                "SELECT id, base_id, folder_id, parent_doc_id FROM kb_docs WHERE id=?", (node_id,)
            ) as cursor:
                row = await cursor.fetchone()
        if not row:
            return fail("文档不存在", 404)
        base_id = row["base_id"]
        folder_id = (body.parent_id or "").strip()
        parent_doc_id = (body.parent_doc_id or "").strip()
        if parent_doc_id:
            async with storage.connect() as db:
                async with db.execute(
                    "SELECT id, base_id, folder_id FROM kb_docs WHERE id=?", (parent_doc_id,)
                ) as cursor:
                    target = await cursor.fetchone()
            if not target or target["base_id"] != base_id:
                return fail("目标文档不存在", 404)
            if await _doc_would_cycle(storage, node_id, base_id, parent_doc_id):
                return fail("不能把文档移动到自身或其子文档下", 400)
            folder_id = target["folder_id"] or ""
            async with storage.connect() as db:
                async with db.execute(
                    "SELECT id FROM kb_docs WHERE base_id=? AND parent_doc_id=? AND id<>?"
                    " ORDER BY sort ASC, updated_at DESC",
                    (base_id, parent_doc_id, node_id),
                ) as cursor:
                    siblings = [item["id"] for item in await cursor.fetchall()]
                position = len(siblings) if body.position < 0 else max(0, min(int(body.position), len(siblings)))
                siblings.insert(position, node_id)
                now = _now()
                for index, sibling_id in enumerate(siblings):
                    await db.execute("UPDATE kb_docs SET sort=? WHERE id=?", (index, sibling_id))
                await db.execute(
                    "UPDATE kb_docs SET parent_doc_id=?, folder_id=?, updated_at=? WHERE id=?",
                    (parent_doc_id, folder_id, now, node_id),
                )
                await db.execute("UPDATE kb_bases SET updated_at=? WHERE id=?", (now, base_id))
                await db.commit()
            await _update_subtree_folder(storage, node_id, base_id, folder_id)
            return ok(
                {
                    "id": node_id,
                    "kind": kind,
                    "base_id": base_id,
                    "parent_id": folder_id,
                    "parent_doc_id": parent_doc_id,
                    "position": position,
                },
                "已移动",
            )

        if folder_id and not await _get_folder(storage, folder_id, base_id):
            folder_id = ""
        async with storage.connect() as db:
            async with db.execute(
                "SELECT id FROM kb_docs WHERE base_id=? AND folder_id=?"
                " AND (parent_doc_id IS NULL OR parent_doc_id='') AND id<>?"
                " ORDER BY sort ASC, updated_at DESC",
                (base_id, folder_id, node_id),
            ) as cursor:
                siblings = [item["id"] for item in await cursor.fetchall()]
            position = len(siblings) if body.position < 0 else max(0, min(int(body.position), len(siblings)))
            siblings.insert(position, node_id)
            now = _now()
            for index, sibling_id in enumerate(siblings):
                await db.execute("UPDATE kb_docs SET sort=? WHERE id=?", (index, sibling_id))
            await db.execute(
                "UPDATE kb_docs SET parent_doc_id='', folder_id=?, updated_at=? WHERE id=?",
                (folder_id, now, node_id),
            )
            await db.execute("UPDATE kb_bases SET updated_at=? WHERE id=?", (now, base_id))
            await db.commit()
        await _update_subtree_folder(storage, node_id, base_id, folder_id)
        return ok(
            {
                "id": node_id,
                "kind": kind,
                "base_id": base_id,
                "parent_id": folder_id,
                "parent_doc_id": "",
                "position": position,
            },
            "已移动",
        )

    folder = await _get_folder(storage, node_id)
    if not folder:
        return fail("文件夹不存在", 404)
    base_id = folder["base_id"]
    parent_id = (body.parent_id or "").strip()
    if parent_id and not await _get_folder(storage, parent_id, base_id):
        parent_id = ""
    if parent_id and await _folder_would_cycle(storage, node_id, base_id, parent_id):
        return fail("不能把文件夹移动到自身或其子目录", 400)
    async with storage.connect() as db:
        async with db.execute(
            "SELECT id FROM kb_folders WHERE base_id=? AND parent_id=? AND id<>?"
            " ORDER BY sort ASC, name ASC",
            (base_id, parent_id, node_id),
        ) as cursor:
            siblings = [item["id"] for item in await cursor.fetchall()]
        position = len(siblings) if body.position < 0 else max(0, min(int(body.position), len(siblings)))
        siblings.insert(position, node_id)
        now = _now()
        for index, sibling_id in enumerate(siblings):
            await db.execute("UPDATE kb_folders SET sort=? WHERE id=?", (index, sibling_id))
        await db.execute(
            "UPDATE kb_folders SET parent_id=?, updated_at=? WHERE id=?", (parent_id, now, node_id)
        )
        await db.execute("UPDATE kb_bases SET updated_at=? WHERE id=?", (now, base_id))
        await db.commit()
    return ok({"id": node_id, "kind": kind, "base_id": base_id, "parent_id": parent_id, "position": position}, "已移动")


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
        async with db.execute("SELECT id FROM kb_docs WHERE base_id=?", (base_id,)) as cursor:
            doc_ids = [row["id"] for row in await cursor.fetchall()]
        for doc_id in doc_ids:
            await db.execute("DELETE FROM kb_doc_versions WHERE doc_id=?", (doc_id,))
        await db.execute("DELETE FROM kb_docs WHERE base_id=?", (base_id,))
        await db.execute("DELETE FROM kb_folders WHERE base_id=?", (base_id,))
        await db.execute("DELETE FROM kb_bases WHERE id=?", (base_id,))
        await db.commit()
    raw = await harness.storage.get_setting("kb_base_ids", "")
    kept = [b for b in raw.split(",") if b and b != base_id]
    await harness.storage.set_setting("kb_base_ids", ",".join(kept))
    return ok({"id": base_id}, "已删除")


@router.get("/knowledge/bases/{base_id}/docs")
async def list_docs(
    base_id: str,
    q: str = "",
    folder_id: str | None = None,
    tag: str = "",
    starred: bool = False,
    limit: int = 200,
    offset: int = 0,
):
    harness = await get_harness()
    await _ensure(harness.storage)
    clauses = ["base_id=?"]
    params: list[Any] = [base_id]
    query = (q or "").strip()
    if query:
        like = f"%{query}%"
        clauses.append("(title LIKE ? OR content LIKE ? OR tags LIKE ?)")
        params.extend([like, like, like])
    if folder_id is not None:
        clauses.append("folder_id=?")
        params.append(folder_id)
    if (tag or "").strip():
        clauses.append("(',' || tags || ',') LIKE ?")
        params.append(f"%,{tag.strip()},%")
    if starred:
        clauses.append("starred=1")
    where = " WHERE " + " AND ".join(clauses)
    limit = max(1, min(int(limit or 200), 1000))
    offset = max(0, int(offset or 0))
    async with harness.storage.connect() as db:
        async with db.execute(f"SELECT count(*) AS n FROM kb_docs{where}", params) as cursor:
            total = int((await cursor.fetchone())[0])
        async with db.execute(
            "SELECT id, base_id, folder_id, title, summary, tags, pinned, starred, views, sort,"
            " length(content) AS size, created_at, updated_at, viewed_at"
            f" FROM kb_docs{where} ORDER BY pinned DESC, sort ASC, updated_at DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ) as cursor:
            items = [dict(row) for row in await cursor.fetchall()]
    for item in items:
        item["tags"] = _tags_list(item.get("tags"))
        item["pinned"] = bool(item.get("pinned"))
        item["starred"] = bool(item.get("starred"))
        item["summary"] = item.get("summary") or _summary("")
    return ok({"total": total, "docs": items})


@router.get("/knowledge/bases/{base_id}/tree")
async def base_tree(base_id: str):
    """返回某知识库的目录树：文件夹 + 文档，供左侧导航渲染。"""
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT id, base_id, parent_id, name, sort, created_at, updated_at"
            " FROM kb_folders WHERE base_id=? ORDER BY sort ASC, name ASC",
            (base_id,),
        ) as cursor:
            folders = [dict(row) for row in await cursor.fetchall()]
        async with db.execute(
            "SELECT id, base_id, folder_id, parent_doc_id, title, pinned, starred, views, sort, updated_at"
            " FROM kb_docs WHERE base_id=? ORDER BY sort ASC, updated_at DESC",
            (base_id,),
        ) as cursor:
            docs = [dict(row) for row in await cursor.fetchall()]
    for doc in docs:
        doc["pinned"] = bool(doc.get("pinned"))
        doc["starred"] = bool(doc.get("starred"))
    return ok({"folders": folders, "docs": docs})


@router.get("/knowledge/docs")
async def list_all_docs(
    q: str = "",
    base_id: str = "",
    tag: str = "",
    starred: bool = False,
    limit: int = 120,
    offset: int = 0,
):
    """跨知识库浏览文档，支持按标签 / 收藏 / 关键词过滤。"""
    harness = await get_harness()
    await _ensure(harness.storage)
    clauses: list[str] = []
    params: list[Any] = []
    query = (q or "").strip()
    if query:
        like = f"%{query}%"
        clauses.append("(d.title LIKE ? OR d.content LIKE ? OR d.tags LIKE ?)")
        params.extend([like, like, like])
    if (base_id or "").strip():
        clauses.append("d.base_id=?")
        params.append(base_id.strip())
    if (tag or "").strip():
        clauses.append("(',' || d.tags || ',') LIKE ?")
        params.append(f"%,{tag.strip()},%")
    if starred:
        clauses.append("d.starred=1")
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    limit = max(1, min(int(limit or 120), 500))
    offset = max(0, int(offset or 0))
    async with harness.storage.connect() as db:
        async with db.execute(f"SELECT count(*) AS n FROM kb_docs d{where}", params) as cursor:
            total = int((await cursor.fetchone())[0])
        async with db.execute(
            "SELECT d.id, d.base_id, d.folder_id, d.title, d.summary, d.tags, d.pinned, d.starred,"
            " d.views, length(d.content) AS size, d.created_at, d.updated_at, b.name AS base_name"
            f" FROM kb_docs d LEFT JOIN kb_bases b ON b.id=d.base_id{where}"
            " ORDER BY d.pinned DESC, d.updated_at DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ) as cursor:
            items = [dict(row) for row in await cursor.fetchall()]
    for item in items:
        item["tags"] = _tags_list(item.get("tags"))
        item["pinned"] = bool(item.get("pinned"))
        item["starred"] = bool(item.get("starred"))
        item["summary"] = item.get("summary") or _summary("")
    return ok({"total": total, "docs": items})


@router.get("/knowledge/docs/{doc_id}")
async def get_doc(doc_id: str):
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT d.id, d.base_id, d.folder_id, d.parent_doc_id, d.title, d.content, d.summary, d.tags, d.pinned,"
            " d.starred, d.views, d.viewed_at, d.created_at, d.updated_at, d.updated_at AS updated,"
            " b.name AS base_name, f.name AS folder_name, p.title AS parent_doc_title"
            " FROM kb_docs d LEFT JOIN kb_bases b ON b.id=d.base_id"
            " LEFT JOIN kb_folders f ON f.id=d.folder_id"
            " LEFT JOIN kb_docs p ON p.id=d.parent_doc_id WHERE d.id=?",
            (doc_id,),
        ) as cursor:
            row = await cursor.fetchone()
    if not row:
        return fail("文档不存在", 404)
    doc = dict(row)
    doc["tags"] = _tags_list(doc.get("tags"))
    doc["pinned"] = bool(doc.get("pinned"))
    doc["starred"] = bool(doc.get("starred"))
    doc["base_name"] = doc.get("base_name") or ""
    doc["folder_name"] = doc.get("folder_name") or ""
    return ok(doc)


@router.post("/knowledge/docs/{doc_id}/view")
async def touch_doc_view(doc_id: str):
    harness = await get_harness()
    await _ensure(harness.storage)
    now = _now()
    async with harness.storage.connect() as db:
        await db.execute("UPDATE kb_docs SET views=COALESCE(views,0)+1, viewed_at=? WHERE id=?", (now, doc_id))
        await db.commit()
    return ok({"id": doc_id, "viewed_at": now})


@router.post("/knowledge/docs/{doc_id}/star")
async def toggle_star(doc_id: str):
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute("SELECT starred FROM kb_docs WHERE id=?", (doc_id,)) as cursor:
            row = await cursor.fetchone()
        if not row:
            return fail("文档不存在", 404)
        new_value = 0 if int(row["starred"] or 0) else 1
        await db.execute("UPDATE kb_docs SET starred=? WHERE id=?", (new_value, doc_id))
        await db.commit()
    return ok({"id": doc_id, "starred": bool(new_value)}, "已收藏" if new_value else "已取消收藏")


@router.get("/knowledge/docs/{doc_id}/related")
async def related_docs(doc_id: str, limit: int = 6):
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute("SELECT * FROM kb_docs WHERE id=?", (doc_id,)) as cursor:
            current = await cursor.fetchone()
        if not current:
            return fail("文档不存在", 404)
        async with db.execute(
            "SELECT id, base_id, folder_id, title, summary, tags, pinned, starred, updated_at"
            " FROM kb_docs WHERE id<>? ORDER BY updated_at DESC LIMIT 400",
            (doc_id,),
        ) as cursor:
            rows = [dict(r) for r in await cursor.fetchall()]
    tags = set(_tags_list(current["tags"]))
    title_terms = {t for t in _tokens(current["title"]) if len(t) >= 2}
    scored = []
    for row in rows:
        row_tags = set(_tags_list(row.get("tags")))
        row_terms = {t for t in _tokens(row.get("title", "")) if len(t) >= 2}
        score = 0.0
        score += len(tags & row_tags) * 3.0
        score += len(title_terms & row_terms) * 2.0
        if row.get("base_id") == current["base_id"]:
            score += 1.0
        if score <= 0:
            continue
        scored.append((score, row))
    scored.sort(key=lambda item: (item[0], item[1].get("updated_at", "")), reverse=True)
    out = []
    for score, row in scored[: max(1, min(limit, 12))]:
        item = dict(row)
        item["tags"] = _tags_list(item.get("tags"))
        item["pinned"] = bool(item.get("pinned"))
        item["starred"] = bool(item.get("starred"))
        item["score"] = round(score, 1)
        out.append(item)
    return ok({"docs": out})


@router.get("/knowledge/docs/{doc_id}/versions")
async def list_versions(doc_id: str):
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT id, doc_id, title, tags, length(content) AS size, created_at"
            " FROM kb_doc_versions WHERE doc_id=? ORDER BY created_at DESC LIMIT 30",
            (doc_id,),
        ) as cursor:
            versions = [dict(row) for row in await cursor.fetchall()]
    for version in versions:
        version["tags"] = _tags_list(version.get("tags"))
    return ok({"versions": versions})


@router.get("/knowledge/docs/{doc_id}/versions/{version_id}")
async def get_version(doc_id: str, version_id: str):
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT id, doc_id, title, content, tags, created_at"
            " FROM kb_doc_versions WHERE id=? AND doc_id=?",
            (version_id, doc_id),
        ) as cursor:
            row = await cursor.fetchone()
    if not row:
        return fail("版本不存在", 404)
    version = dict(row)
    version["tags"] = _tags_list(version.get("tags"))
    return ok(version)


@router.post("/knowledge/docs/{doc_id}/versions/{version_id}/restore")
async def restore_version(doc_id: str, version_id: str):
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT * FROM kb_doc_versions WHERE id=? AND doc_id=?", (version_id, doc_id)
        ) as cursor:
            version = await cursor.fetchone()
        async with db.execute("SELECT * FROM kb_docs WHERE id=?", (doc_id,)) as cursor:
            current = await cursor.fetchone()
    if not version:
        return fail("版本不存在", 404)
    if not current:
        return fail("文档不存在", 404)
    version = dict(version)
    await _snapshot(harness.storage, dict(current))
    now = _now()
    async with harness.storage.connect() as db:
        await db.execute(
            "UPDATE kb_docs SET title=?, content=?, summary=?, tags=?, updated_at=? WHERE id=?",
            (
                version["title"] or current["title"],
                version["content"],
                _summary(version["content"]),
                version.get("tags", ""),
                now,
                doc_id,
            ),
        )
        await db.commit()
    return ok({"id": doc_id}, "已恢复历史版本")


@router.get("/knowledge/docs/{doc_id}/download")
async def download_doc(doc_id: str):
    from fastapi import Response

    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute("SELECT title, content FROM kb_docs WHERE id=?", (doc_id,)) as cursor:
            row = await cursor.fetchone()
    if not row:
        return fail("文档不存在", 404)
    filename = re.sub(r'[\\/:*?"<>|]+', "_", row["title"] or "document")[:80] or "document"
    body = f"# {row['title']}\n\n{row['content']}" if not row["content"].lstrip().startswith("#") else row["content"]
    return Response(
        content=body,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}.md"},
    )


async def _create_doc(
    base_id: str,
    title: str,
    content: str,
    tags: str | list[str] | None = None,
    pinned: bool = False,
    starred: bool = False,
    folder_id: str = "",
    parent_doc_id: str = "",
):
    content = (content or "")[:MAX_DOC_CHARS]
    harness = await get_harness()
    await _ensure(harness.storage)
    if not await _get_base(harness.storage, base_id):
        return None, "知识库不存在"
    folder_id = (folder_id or "").strip()
    if folder_id and not await _get_folder(harness.storage, folder_id, base_id):
        folder_id = ""
    parent_doc_id = (parent_doc_id or "").strip()
    if parent_doc_id:
        async with harness.storage.connect() as db:
            async with db.execute(
                "SELECT id, base_id, folder_id FROM kb_docs WHERE id=?", (parent_doc_id,)
            ) as cursor:
                parent = await cursor.fetchone()
        if not parent or parent["base_id"] != base_id:
            parent_doc_id = ""
        elif not folder_id:
            folder_id = parent["folder_id"] or ""
    doc_id = "doc_" + uuid.uuid4().hex[:12]
    now = _now()
    clean_title = (title or "").strip()[:200] or _summary(content, 40) or "未命名文档"
    async with harness.storage.connect() as db:
        if parent_doc_id:
            cursor_sql = (
                "SELECT COALESCE(MAX(sort), -1) + 1 AS n FROM kb_docs"
                " WHERE base_id=? AND parent_doc_id=?"
            )
            cursor_params = (base_id, parent_doc_id)
        else:
            cursor_sql = (
                "SELECT COALESCE(MAX(sort), -1) + 1 AS n FROM kb_docs"
                " WHERE base_id=? AND folder_id=? AND (parent_doc_id IS NULL OR parent_doc_id='')"
            )
            cursor_params = (base_id, folder_id)
        async with db.execute(cursor_sql, cursor_params) as cursor:
            next_sort = int((await cursor.fetchone())[0] or 0)
        await db.execute(
            "INSERT INTO kb_docs(id, base_id, folder_id, parent_doc_id, title, content, summary, tags, pinned, starred, views,"
            " sort, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,0,?,?,?)",
            (
                doc_id,
                base_id,
                folder_id,
                parent_doc_id,
                clean_title,
                content,
                _summary(content),
                _clean_tags(tags),
                1 if pinned else 0,
                1 if starred else 0,
                next_sort,
                now,
                now,
            ),
        )
        await db.execute("UPDATE kb_bases SET updated_at=? WHERE id=?", (now, base_id))
        await db.commit()
    return {"id": doc_id, "title": clean_title, "size": len(content), "parent_doc_id": parent_doc_id}, None


@router.post("/knowledge/bases/{base_id}/docs/text")
async def add_doc_text(base_id: str, body: DocTextBody):
    doc, error = await _create_doc(
        base_id,
        body.title,
        body.content,
        body.tags,
        body.pinned,
        body.starred,
        body.folder_id,
        body.parent_doc_id,
    )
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
    title = doc["title"] if body.title is None else ((body.title or "").strip()[:200] or "未命名文档")
    tags = doc.get("tags", "") if body.tags is None else _clean_tags(body.tags)
    pinned = int(doc.get("pinned") or 0) if body.pinned is None else (1 if body.pinned else 0)
    starred = int(doc.get("starred") or 0) if body.starred is None else (1 if body.starred else 0)
    if body.folder_id is None:
        folder_id = doc.get("folder_id") or ""
    else:
        folder_id = (body.folder_id or "").strip()
        if folder_id and not await _get_folder(harness.storage, folder_id, base_id):
            folder_id = ""
    content_changed = content != doc["content"] or title != doc["title"]
    if content_changed:
        await _snapshot(harness.storage, doc)
    now = _now()
    async with harness.storage.connect() as db:
        await db.execute(
            "UPDATE kb_docs SET base_id=?, folder_id=?, title=?, content=?, summary=?, tags=?, pinned=?,"
            " starred=?, updated_at=? WHERE id=?",
            (base_id, folder_id, title, content, _summary(content), tags, pinned, starred, now, doc_id),
        )
        await db.execute("UPDATE kb_bases SET updated_at=? WHERE id=?", (now, base_id))
        await db.commit()
    return ok(
        {"id": doc_id, "base_id": base_id, "folder_id": folder_id, "title": title, "size": len(content)},
        "已保存",
    )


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
    folder_id = doc.get("folder_id") or ""
    parent_doc_id = doc.get("parent_doc_id") or ""
    async with harness.storage.connect() as db:
        if parent_doc_id:
            cursor_sql = (
                "SELECT COALESCE(MAX(sort), -1) + 1 AS n FROM kb_docs WHERE base_id=? AND parent_doc_id=?"
            )
            cursor_params = (doc["base_id"], parent_doc_id)
        else:
            cursor_sql = (
                "SELECT COALESCE(MAX(sort), -1) + 1 AS n FROM kb_docs"
                " WHERE base_id=? AND folder_id=? AND (parent_doc_id IS NULL OR parent_doc_id='')"
            )
            cursor_params = (doc["base_id"], folder_id)
        async with db.execute(cursor_sql, cursor_params) as cursor:
            next_sort = int((await cursor.fetchone())[0] or 0)
        await db.execute(
            "INSERT INTO kb_docs(id, base_id, folder_id, parent_doc_id, title, content, summary, tags, pinned, starred, views,"
            " sort, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,0,?,?,?)",
            (
                new_id,
                doc["base_id"],
                folder_id,
                parent_doc_id,
                f"{doc['title']}（副本）"[:200],
                doc["content"],
                doc.get("summary", ""),
                doc.get("tags", ""),
                0,
                0,
                next_sort,
                now,
                now,
            ),
        )
        await db.execute("UPDATE kb_bases SET updated_at=? WHERE id=?", (now, doc["base_id"]))
        await db.commit()
    return ok({"id": new_id, "title": doc["title"], "base_id": doc["base_id"]}, "已复制")


@router.delete("/knowledge/docs/{doc_id}")
async def delete_doc(doc_id: str):
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT base_id, folder_id, parent_doc_id FROM kb_docs WHERE id=?", (doc_id,)
        ) as cursor:
            row = await cursor.fetchone()
        if row:
            # 子文档上移一层，避免成为孤立节点。
            await db.execute(
                "UPDATE kb_docs SET parent_doc_id=?, folder_id=? WHERE parent_doc_id=?",
                (row["parent_doc_id"] or "", row["folder_id"] or "", doc_id),
            )
        await db.execute("DELETE FROM kb_doc_versions WHERE doc_id=?", (doc_id,))
        await db.execute("DELETE FROM kb_docs WHERE id=?", (doc_id,))
        await db.commit()
    if row:
        await _touch_base(harness.storage, row["base_id"])
    return ok({"id": doc_id}, "已删除")


@router.post("/knowledge/search")
async def search(body: SearchBody):
    hits, terms, took_ms, total = await search_documents(body.query, body.base_ids or None, limit=body.limit)
    return ok({"total": total, "hits": hits, "terms": terms, "took_ms": took_ms})
