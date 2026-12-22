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
import json
import os
import re
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import jieba
from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel

from configs.configs import HTML_PAGES_DIR, prefix
from configs.models import PROVIDERS, resolve
from core.harness import get_harness
from extensions.common import fail, ok

router = APIRouter(prefix=prefix, tags=["knowledge"])

MAX_DOC_CHARS = 400_000
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_ASSET_BYTES = 25 * 1024 * 1024
CHUNK_SIZE = 420
CHUNK_OVERLAP = 80
SNIPPET_CHARS = 180
AI_CONTEXT_CHARS = 14_000
AI_SELECTION_CHARS = 6_000
_TOKEN_RE = re.compile(r"\s+")
_WS_RE = re.compile(r"\s+")
_TAG_SPLIT_RE = re.compile(r"[,，、;；]")
_ASSET_ID_RE = re.compile(r"^ast_[0-9a-f]{12}$")
_SYNC_ID_RE = re.compile(r"^syn_[0-9a-f]{12}$")
_COMMENT_ID_RE = re.compile(r"^cmt_[0-9a-f]{12}$")
_ASSET_CSP = "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; sandbox"

SCHEMA = """
CREATE TABLE IF NOT EXISTS kb_bases (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    color TEXT DEFAULT '',
    sort INTEGER DEFAULT 0,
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
    updated_at TEXT NOT NULL,
    doc_type TEXT DEFAULT '',
    html_page_id TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS kb_html_pages (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    base_id TEXT DEFAULT '',
    folder_id TEXT DEFAULT '',
    parent_doc_id TEXT DEFAULT '',
    doc_id TEXT DEFAULT '',
    filename TEXT DEFAULT '',
    size INTEGER DEFAULT 0,
    source TEXT DEFAULT 'ai',
    session_id TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kb_doc_versions (
    id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL,
    title TEXT DEFAULT '',
    content TEXT DEFAULT '',
    tags TEXT DEFAULT '',
    label TEXT DEFAULT '',
    author TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kb_comments (
    id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL,
    quote TEXT DEFAULT '',
    content TEXT NOT NULL,
    author TEXT DEFAULT '',
    resolved INTEGER DEFAULT 0,
    resolved_at TEXT DEFAULT '',
    replies TEXT DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kb_sync_blocks (
    id TEXT PRIMARY KEY,
    content TEXT DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kb_assets (
    id TEXT PRIMARY KEY,
    name TEXT DEFAULT '',
    mime TEXT DEFAULT '',
    size INTEGER DEFAULT 0,
    path TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_kb_folders_base ON kb_folders(base_id);
CREATE INDEX IF NOT EXISTS ix_kb_docs_base ON kb_docs(base_id);
CREATE INDEX IF NOT EXISTS ix_kb_versions_doc ON kb_doc_versions(doc_id);
CREATE INDEX IF NOT EXISTS ix_kb_comments_doc ON kb_comments(doc_id);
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


_FLOW_CONTAINER_RE = re.compile(r"(?ms)^:::[ \t]*flow\b[^\n]*\n(.*?)^:::[ \t]*$")
_MINDMAP_CONTAINER_RE = re.compile(r"(?ms)^:::[ \t]*mindmap\b[^\n]*\n(.*?)^:::[ \t]*$")

_FLOW_TYPE_LABELS = {
    "start": "开始",
    "end": "结束",
    "process": "处理",
    "decision": "判断",
    "io": "输入/输出",
    "database": "数据库",
    "note": "备注",
    "subprocess": "子流程",
    "document": "文档",
    "multidoc": "多文档",
    "preparation": "准备",
    "manual": "人工操作",
    "manualinput": "手动输入",
    "delay": "延迟",
    "connector": "连接点",
    "offpage": "跨页连接",
}


def _text_value(value: Any) -> str:
    if isinstance(value, dict):
        value = value.get("value") or value.get("text") or ""
    return str(value or "").strip()


def _flow_ai_text(raw: str) -> str:
    """把 flowchart 的 JSON 图结构转换成 AI 易读的节点 + 连线描述。"""
    raw = (raw or "").strip()
    if not raw:
        return ""
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("nodes"), list):
        return "【流程图】\n" + raw
    nodes = [item for item in data.get("nodes") or [] if isinstance(item, dict)]
    edges = [item for item in data.get("edges") or [] if isinstance(item, dict)]
    lines = ["【流程图】", "节点："]
    if not nodes:
        lines.append("- （无节点）")
    label_of: dict[str, str] = {}
    for node in nodes:
        node_id = str(node.get("id") or "")
        text = _text_value(node.get("text")) or "未命名节点"
        kind = str(node.get("type") or "process")
        kind_label = _FLOW_TYPE_LABELS.get(kind, kind)
        if node_id:
            label_of[node_id] = text
            lines.append(f"- {text}（类型：{kind_label}；ID：{node_id}）")
        else:
            lines.append(f"- {text}（类型：{kind_label}）")
    lines.append("连线：")
    if not edges:
        lines.append("- （无连线）")
    for edge in edges:
        source = str(edge.get("sourceNodeId") or edge.get("source") or edge.get("sourceId") or "")
        target = str(edge.get("targetNodeId") or edge.get("target") or edge.get("targetId") or "")
        source_label = label_of.get(source, source or "未知节点")
        target_label = label_of.get(target, target or "未知节点")
        label = _text_value(edge.get("text"))
        if label:
            lines.append(f"- {source_label} --[{label}]--> {target_label}")
        else:
            lines.append(f"- {source_label} --> {target_label}")
    return "\n".join(lines)


def _mindmap_root(raw: str) -> dict[str, Any] | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if isinstance(data, dict):
        root = data.get("root") if isinstance(data.get("root"), dict) else data
        if isinstance(root, dict) and ("text" in root or "children" in root or "id" in root):
            return root
    return None


def _mindmap_ai_text(raw: str) -> str:
    """把思维导图树转换成缩进大纲，保留层级、备注与分支文本。"""
    raw = (raw or "").strip()
    if not raw:
        return ""
    root = _mindmap_root(raw)
    if not root:
        return "【思维导图】\n" + raw
    lines = ["【思维导图】（缩进表示层级从属关系）"]

    def walk(node: Any, depth: int) -> None:
        if not isinstance(node, dict) or depth > 12:
            return
        text = _text_value(node.get("text")) or "未命名主题"
        note = _text_value(node.get("note"))
        suffix = f"（备注：{note}）" if note else ""
        lines.append("  " * depth + f"- {text}{suffix}")
        for child in node.get("children") or []:
            walk(child, depth + 1)

    walk(root, 0)
    return "\n".join(lines)


def to_ai_markdown(text: str) -> str:
    """把文档中的流程图 / 思维导图容器替换为 AI 可直接理解的结构化文本。"""
    value = text or ""
    value = _FLOW_CONTAINER_RE.sub(lambda m: "\n" + _flow_ai_text(m.group(1)) + "\n", value)
    value = _MINDMAP_CONTAINER_RE.sub(lambda m: "\n" + _mindmap_ai_text(m.group(1)) + "\n", value)
    return value


def _diagram_counts(text: str) -> dict[str, int]:
    value = text or ""
    return {
        "flow": len(_FLOW_CONTAINER_RE.findall(value)),
        "mindmap": len(_MINDMAP_CONTAINER_RE.findall(value)),
    }


def _diagram_summary(counts: dict[str, int]) -> str:
    parts = []
    if counts.get("flow"):
        parts.append(f"流程图 {counts['flow']} 个")
    if counts.get("mindmap"):
        parts.append(f"思维导图 {counts['mindmap']} 个")
    return "、".join(parts)


def _plain(text: str) -> str:
    """去掉常见 Markdown 标记，用于摘要与检索片段。"""
    text = text or ""
    text = _FLOW_CONTAINER_RE.sub(lambda m: " " + _flow_ai_text(m.group(1)) + " ", text)
    text = _MINDMAP_CONTAINER_RE.sub(lambda m: " " + _mindmap_ai_text(m.group(1)) + " ", text)
    text = re.sub(r"(?ms)^:::[ \t]*(?:bitable|columns)\b.*?^:::[ \t]*$", " ", text)
    text = re.sub(r"(?m)^[ \t]*:::[ \t]*\S*.*$", " ", text)
    text = re.sub(r"(?ms)^\$\$.*?^\$\$[ \t]*$", " ", text)
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"</?[a-zA-Z][^>]*>", " ", text)
    text = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", text)
    text = re.sub(r"(?m)^\s{0,3}>\s?", "", text)
    text = re.sub(r"(?m)^\s{0,3}([-*+]|\d+[.)])\s+", "", text)
    text = re.sub(r"(\*\*|__|~~|\*)", "", text)
    return _WS_RE.sub(" ", text).strip()


def _live(alias: str = "") -> str:
    """未进入回收站的文档过滤条件。"""
    column = f"{alias}.deleted_at" if alias else "deleted_at"
    return f"({column} IS NULL OR {column}='')"


def _settings_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    try:
        data = json.loads(value or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _settings_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        try:
            json.loads(value)
        except ValueError:
            return ""
        return value
    try:
        return json.dumps(value, ensure_ascii=False)[:4000]
    except (TypeError, ValueError):
        return ""


def _replies_list(value: Any) -> list[dict[str, Any]]:
    try:
        data = json.loads(value or "[]")
    except (TypeError, ValueError):
        return []
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


def _comment_out(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "doc_id": row.get("doc_id", ""),
        "quote": row.get("quote") or "",
        "content": row.get("content") or "",
        "author": row.get("author") or "",
        "resolved": bool(row.get("resolved")),
        "resolved_at": row.get("resolved_at") or "",
        "replies": _replies_list(row.get("replies")),
        "created_at": row.get("created_at", ""),
        "updated_at": row.get("updated_at", "") or row.get("created_at", ""),
    }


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
    try:
        HTML_PAGES_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    async with storage.connect() as db:
        await db.executescript(SCHEMA)
        await _add_columns(
            db,
            "kb_bases",
            {
                "description": "TEXT DEFAULT ''",
                "color": "TEXT DEFAULT ''",
                "sort": "INTEGER DEFAULT 0",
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
                "deleted_at": "TEXT DEFAULT ''",
                "is_template": "INTEGER DEFAULT 0",
                "settings": "TEXT DEFAULT ''",
                "owner": "TEXT DEFAULT ''",
                "last_editor": "TEXT DEFAULT ''",
                "doc_type": "TEXT DEFAULT ''",
                "html_page_id": "TEXT DEFAULT ''",
            },
        )
        await _add_columns(
            db,
            "kb_doc_versions",
            {"label": "TEXT DEFAULT ''", "author": "TEXT DEFAULT ''"},
        )
        try:
            await db.execute("CREATE INDEX IF NOT EXISTS ix_kb_docs_folder ON kb_docs(folder_id)")
        except Exception:
            pass
        try:
            await db.execute("CREATE INDEX IF NOT EXISTS ix_kb_docs_updated ON kb_docs(updated_at)")
        except Exception:
            pass
        try:
            await db.execute("CREATE INDEX IF NOT EXISTS ix_kb_comments_doc ON kb_comments(doc_id)")
        except Exception:
            pass
        await db.execute("UPDATE kb_bases SET updated_at=created_at WHERE updated_at IS NULL OR updated_at=''")
        await db.execute("UPDATE kb_docs SET updated_at=created_at WHERE updated_at IS NULL OR updated_at=''")
        await db.execute("UPDATE kb_docs SET summary=substr(content,1,180) WHERE summary IS NULL OR summary=''")
        await db.execute("UPDATE kb_docs SET deleted_at='' WHERE deleted_at IS NULL")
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
    clauses, params = [_live("d")], []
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
        ai_content = to_ai_markdown(row.get("content", ""))
        score = _score_text(row.get("title", ""), ai_content, row.get("tags", ""), terms, query)
        if score <= 0:
            continue
        ranked.append(
            {
                "id": row["id"],
                "base_id": row["base_id"],
                "base_name": row.get("base_name") or "",
                "title": row.get("title") or "未命名文档",
                "snippet": _snippet(ai_content, terms, query),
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
        for chunk in _chunks(to_ai_markdown(row.get("content", ""))):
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
    lines = [
        "# 知识库检索结果",
        "请优先依据以下资料作答；引用时注明来源标题，资料不足时如实说明。",
        "资料中的流程图与思维导图已转换为结构化文本（节点、连线、层级关系），请直接利用其中的信息进行理解与推理。",
    ]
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
            f" FROM kb_docs d LEFT JOIN kb_bases b ON b.id=d.base_id"
            f" WHERE d.id IN ({placeholders}) AND {_live('d')}",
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
        raw = row.get("content") or ""
        counts = _diagram_counts(raw)
        content = to_ai_markdown(raw)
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
                "diagrams": counts,
            }
        )
    return out


def format_explicit_docs(docs: list[dict[str, Any]]) -> str:
    if not docs:
        return ""
    lines = [
        "# 用户显式引用的资料",
        "请优先依据以下资料作答；引用时注明来源标题，资料不足时如实说明，不要编造资料中没有的内容。",
        "文档中的流程图与思维导图已转换为 AI 可读的结构化文本：流程图包含节点文本、节点类型与连线（起点 --[标签]--> 终点）；思维导图以缩进列表表示层级从属关系。请直接利用这些节点、连线与层级信息完成理解、推理或任务执行。",
    ]
    for index, doc in enumerate(docs, 1):
        meta_parts = [doc.get("base_name") or "", ",".join(doc.get("tags") or [])]
        diagram_text = _diagram_summary(doc.get("diagrams") or {})
        if diagram_text:
            meta_parts.append(f"含{diagram_text}（已结构化）")
        meta = " / ".join(part for part in meta_parts if part)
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
    if not base_id:
        return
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


async def _sync_subtree_location(storage, root_doc_id: str, base_id: str, folder_id: str) -> None:
    """文档跨知识库 / 独立文档移动后，同步其全部子文档的 base_id 与 folder_id。"""
    descendants = await _descendant_doc_ids(storage, root_doc_id)
    if not descendants:
        return
    async with storage.connect() as db:
        for child_id in descendants:
            await db.execute(
                "UPDATE kb_docs SET base_id=?, folder_id=? WHERE id=?",
                (base_id, folder_id, child_id),
            )
        await db.commit()


async def _snapshot(
    storage,
    doc: dict[str, Any],
    keep: int = 30,
    label: str = "",
    author: str = "",
    force: bool = False,
) -> str:
    """保存文档当前内容为历史版本，并裁剪过旧记录。"""
    if not force and not (doc.get("content") or "").strip():
        return ""
    if not force:
        async with storage.connect() as db:
            async with db.execute(
                "SELECT content FROM kb_doc_versions WHERE doc_id=? ORDER BY created_at DESC LIMIT 1",
                (doc["id"],),
            ) as cursor:
                latest = await cursor.fetchone()
            if latest and (latest["content"] or "") == (doc.get("content") or ""):
                return ""
    version_id = "ver_" + uuid.uuid4().hex[:12]
    async with storage.connect() as db:
        await db.execute(
            "INSERT INTO kb_doc_versions(id, doc_id, title, content, tags, label, author, created_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (
                version_id,
                doc["id"],
                doc.get("title", ""),
                doc.get("content", ""),
                doc.get("tags", ""),
                (label or "")[:80],
                (author or doc.get("last_editor") or "")[:60],
                _now(),
            ),
        )
        await db.execute(
            "DELETE FROM kb_doc_versions WHERE doc_id=? AND id NOT IN ("
            " SELECT id FROM kb_doc_versions WHERE doc_id=? ORDER BY created_at DESC LIMIT ?)",
            (doc["id"], doc["id"], keep),
        )
        await db.commit()
    return version_id


async def _descendant_doc_ids(storage, doc_id: str) -> list[str]:
    """返回某文档的全部后代文档 id（不含自身）。"""
    async with storage.connect() as db:
        async with db.execute("SELECT id, parent_doc_id FROM kb_docs") as cursor:
            rows = await cursor.fetchall()
    children: dict[str, list[str]] = {}
    for row in rows:
        children.setdefault(row["parent_doc_id"] or "", []).append(row["id"])
    out: list[str] = []
    seen: set[str] = {doc_id}
    stack = [doc_id]
    while stack:
        current = stack.pop()
        for child in children.get(current, []):
            if child in seen:
                continue
            seen.add(child)
            out.append(child)
            stack.append(child)
    return out


async def _purge_docs(storage, doc_ids: list[str]) -> None:
    if not doc_ids:
        return
    async with storage.connect() as db:
        for doc_id in doc_ids:
            await db.execute("DELETE FROM kb_doc_versions WHERE doc_id=?", (doc_id,))
            await db.execute("DELETE FROM kb_comments WHERE doc_id=?", (doc_id,))
            await db.execute("DELETE FROM kb_docs WHERE id=?", (doc_id,))
        await db.commit()


async def _doc_row(storage, doc_id: str, live_only: bool = True) -> dict[str, Any] | None:
    sql = "SELECT * FROM kb_docs WHERE id=?"
    if live_only:
        sql += f" AND {_live()}"
    async with storage.connect() as db:
        async with db.execute(sql, (doc_id,)) as cursor:
            row = await cursor.fetchone()
    return dict(row) if row else None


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


class BaseOrderBody(BaseModel):
    ids: list[str] = []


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
    owner: str = ""
    is_template: bool = False


class DocUpdateBody(BaseModel):
    title: str | None = None
    content: str | None = None
    base_id: str | None = None
    tags: str | list[str] | None = None
    pinned: bool | None = None
    starred: bool | None = None
    folder_id: str | None = None
    parent_doc_id: str | None = None
    settings: dict[str, Any] | str | None = None
    is_template: bool | None = None
    owner: str | None = None
    editor: str | None = None


class FolderBody(BaseModel):
    name: str = ""
    parent_id: str = ""


class FolderUpdateBody(BaseModel):
    name: str | None = None
    parent_id: str | None = None


class MoveBody(BaseModel):
    kind: str = "doc"  # doc | folder
    id: str = ""
    base_id: str | None = None  # 目标知识库；留空字符串表示独立文档
    parent_id: str = ""  # 目标文件夹（doc）或父文件夹（folder）
    parent_doc_id: str = ""  # 目标父文档（doc 嵌套为子文档时使用）
    position: int = -1


class DocCreateBody(DocTextBody):
    base_id: str = ""  # 留空表示不属于任何知识库的独立文档


class VersionBody(BaseModel):
    label: str = ""
    author: str = ""


class CommentBody(BaseModel):
    quote: str = ""
    content: str = ""
    author: str = ""


class CommentUpdateBody(BaseModel):
    content: str | None = None
    resolved: bool | None = None
    reply: str | None = None
    author: str = ""


class SyncBody(BaseModel):
    content: str = ""


class AiBody(BaseModel):
    doc_id: str = ""
    action: str = "ask"
    question: str = ""
    selection: str = ""
    content: str = ""
    language: str = "英语"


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
            f" COALESCE(sum(views), 0) AS views FROM kb_docs WHERE {_live()}"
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
            "SELECT count(*) AS n FROM kb_docs WHERE deleted_at IS NOT NULL AND deleted_at<>''"
        ) as cursor:
            trashed = int((await cursor.fetchone())[0])
        async with db.execute(
            f"SELECT count(*) AS n FROM kb_docs WHERE (base_id IS NULL OR base_id='') AND {_live()}"
        ) as cursor:
            standalone = int((await cursor.fetchone())[0])
        async with db.execute(
            "SELECT d.id, d.base_id, d.title, d.summary, d.tags, d.pinned, d.starred, d.views,"
            " d.updated_at, d.created_at, b.name AS base_name"
            " FROM kb_docs d LEFT JOIN kb_bases b ON b.id=d.base_id"
            f" WHERE {_live('d')}"
            " ORDER BY d.pinned DESC, d.updated_at DESC LIMIT 8"
        ) as cursor:
            recent = [dict(r) for r in await cursor.fetchall()]
        async with db.execute(
            "SELECT d.id, d.base_id, d.title, d.summary, d.tags, d.pinned, d.starred, d.views,"
            " d.updated_at, d.created_at, b.name AS base_name"
            " FROM kb_docs d LEFT JOIN kb_bases b ON b.id=d.base_id"
            f" WHERE d.starred=1 AND {_live('d')} ORDER BY d.updated_at DESC LIMIT 8"
        ) as cursor:
            favorites = [dict(r) for r in await cursor.fetchall()]
        async with db.execute(
            "SELECT d.id, d.base_id, d.title, d.summary, d.tags, d.pinned, d.starred, d.views,"
            " d.viewed_at, d.updated_at, b.name AS base_name"
            " FROM kb_docs d LEFT JOIN kb_bases b ON b.id=d.base_id"
            f" WHERE d.viewed_at<>'' AND {_live('d')} ORDER BY d.viewed_at DESC LIMIT 8"
        ) as cursor:
            viewed = [dict(r) for r in await cursor.fetchall()]
        async with db.execute(
            "SELECT b.id, b.name, b.color, count(d.id) AS doc_count"
            " FROM kb_bases b LEFT JOIN kb_docs d ON d.base_id=b.id AND "
            + _live("d")
            + " GROUP BY b.id ORDER BY doc_count DESC, b.updated_at DESC LIMIT 6"
        ) as cursor:
            top_bases = [dict(r) for r in await cursor.fetchall()]
        async with db.execute(f"SELECT tags FROM kb_docs WHERE tags<>'' AND {_live()}") as cursor:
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
            "trashed": trashed,
            "standalone": standalone,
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
            "SELECT id, name, description, color, sort, created_at, updated_at FROM kb_bases"
            " ORDER BY sort ASC, updated_at DESC, created_at DESC"
        ) as cursor:
            bases = [dict(row) for row in await cursor.fetchall()]
        async with db.execute(
            f"SELECT base_id, count(*) AS n FROM kb_docs WHERE {_live()} GROUP BY base_id"
        ) as cursor:
            counts = {row["base_id"]: int(row["n"]) for row in await cursor.fetchall()}
    standalone = int(counts.get("", 0) + counts.get(None, 0))
    return ok(
        {
            "total": len(bases),
            "bases": [_base_out(base, counts.get(base["id"], 0)) for base in bases],
            "standalone": {"doc_count": standalone},
        }
    )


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
            f"SELECT folder_id, count(*) AS n FROM kb_docs WHERE base_id=? AND {_live()} GROUP BY folder_id",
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
        source_base = row["base_id"] or ""
        target_base = source_base if body.base_id is None else (body.base_id or "").strip()
        base_changed = target_base != source_base
        if base_changed and target_base and not await _get_base(storage, target_base):
            return fail("目标知识库不存在", 404)
        folder_id = (body.parent_id or "").strip()
        parent_doc_id = (body.parent_doc_id or "").strip()
        if parent_doc_id:
            async with storage.connect() as db:
                async with db.execute(
                    "SELECT id, base_id, folder_id FROM kb_docs WHERE id=? AND "
                    + ("(base_id IS NULL OR base_id='')" if not target_base else "base_id=?"),
                    (parent_doc_id,) if not target_base else (parent_doc_id, target_base),
                ) as cursor:
                    target = await cursor.fetchone()
            if not target:
                return fail("目标文档不存在", 404)
            if parent_doc_id == node_id:
                return fail("不能把文档移动到自身或其子文档下", 400)
            if target_base == "":
                if parent_doc_id in set(await _descendant_doc_ids(storage, node_id)):
                    return fail("不能把文档移动到自身或其子文档下", 400)
            elif await _doc_would_cycle(storage, node_id, target_base, parent_doc_id):
                return fail("不能把文档移动到自身或其子文档下", 400)
            folder_id = target["folder_id"] or ""
        elif folder_id:
            if target_base == "" or not await _get_folder(storage, folder_id, target_base):
                folder_id = ""
        if target_base == "":
            folder_id = ""
        base_where = "(base_id IS NULL OR base_id='')" if not target_base else "base_id=?"
        base_params: list[Any] = [] if not target_base else [target_base]
        async with storage.connect() as db:
            if parent_doc_id:
                sibling_sql = (
                    f"SELECT id FROM kb_docs WHERE {base_where} AND parent_doc_id=? AND id<>?"
                    " ORDER BY sort ASC, updated_at DESC"
                )
                sibling_params = [*base_params, parent_doc_id, node_id]
            else:
                sibling_sql = (
                    f"SELECT id FROM kb_docs WHERE {base_where} AND folder_id=?"
                    " AND (parent_doc_id IS NULL OR parent_doc_id='') AND id<>?"
                    " ORDER BY sort ASC, updated_at DESC"
                )
                sibling_params = [*base_params, folder_id, node_id]
            async with db.execute(sibling_sql, sibling_params) as cursor:
                siblings = [item["id"] for item in await cursor.fetchall()]
            position = len(siblings) if body.position < 0 else max(0, min(int(body.position), len(siblings)))
            siblings.insert(position, node_id)
            now = _now()
            for index, sibling_id in enumerate(siblings):
                await db.execute("UPDATE kb_docs SET sort=? WHERE id=?", (index, sibling_id))
            await db.execute(
                "UPDATE kb_docs SET base_id=?, parent_doc_id=?, folder_id=?, updated_at=? WHERE id=?",
                (target_base, parent_doc_id, folder_id, now, node_id),
            )
            if target_base:
                await db.execute("UPDATE kb_bases SET updated_at=? WHERE id=?", (now, target_base))
            if source_base and source_base != target_base:
                await db.execute("UPDATE kb_bases SET updated_at=? WHERE id=?", (now, source_base))
            await db.commit()
        if base_changed:
            await _sync_subtree_location(storage, node_id, target_base, folder_id)
        else:
            await _update_subtree_folder(storage, node_id, target_base, folder_id)
        return ok(
            {
                "id": node_id,
                "kind": kind,
                "base_id": target_base,
                "previous_base_id": source_base,
                "parent_id": folder_id,
                "parent_doc_id": parent_doc_id,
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


@router.post("/knowledge/bases/reorder")
async def reorder_bases(body: BaseOrderBody):
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT id FROM kb_bases ORDER BY sort ASC, updated_at DESC, created_at DESC"
        ) as cursor:
            existing = [row["id"] for row in await cursor.fetchall()]
        ordered: list[str] = []
        for item in body.ids or []:
            item_id = str(item or "").strip()
            if item_id and item_id in existing and item_id not in ordered:
                ordered.append(item_id)
        ordered.extend(item_id for item_id in existing if item_id not in ordered)
        for index, item_id in enumerate(ordered):
            await db.execute("UPDATE kb_bases SET sort=? WHERE id=?", (index, item_id))
        await db.commit()
    return ok({"ids": ordered}, "排序已保存")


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
        async with db.execute("SELECT COALESCE(MIN(sort), 0) - 1 AS n FROM kb_bases") as cursor:
            next_sort = int((await cursor.fetchone())[0] or 0)
        await db.execute(
            "INSERT INTO kb_bases(id, name, description, color, sort, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            (base_id, name, (body.description or "").strip()[:300], _clean_color(body.color), next_sort, now, now),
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
            await db.execute("DELETE FROM kb_comments WHERE doc_id=?", (doc_id,))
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
    clauses = ["base_id=?", _live()]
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
            " length(content) AS size, created_at, updated_at, viewed_at, doc_type, html_page_id"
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
            "SELECT id, base_id, folder_id, parent_doc_id, title, pinned, starred, views, sort, updated_at,"
            " is_template, last_editor, doc_type, html_page_id"
            f" FROM kb_docs WHERE base_id=? AND {_live()} ORDER BY sort ASC, updated_at DESC",
            (base_id,),
        ) as cursor:
            docs = [dict(row) for row in await cursor.fetchall()]
    for doc in docs:
        doc["pinned"] = bool(doc.get("pinned"))
        doc["starred"] = bool(doc.get("starred"))
        doc["is_template"] = bool(doc.get("is_template"))
    return ok({"folders": folders, "docs": docs})


@router.get("/knowledge/standalone/tree")
async def standalone_tree():
    """返回不属于任何知识库的独立文档列表。"""
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT id, base_id, folder_id, parent_doc_id, title, pinned, starred, views, sort, updated_at,"
            " is_template, last_editor, doc_type, html_page_id"
            f" FROM kb_docs WHERE (base_id IS NULL OR base_id='') AND {_live()}"
            " ORDER BY sort ASC, updated_at DESC"
        ) as cursor:
            docs = [dict(row) for row in await cursor.fetchall()]
    for doc in docs:
        doc["base_id"] = ""
        doc["folder_id"] = ""
        doc["pinned"] = bool(doc.get("pinned"))
        doc["starred"] = bool(doc.get("starred"))
        doc["is_template"] = bool(doc.get("is_template"))
    return ok({"folders": [], "docs": docs})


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
    clauses: list[str] = [_live("d")]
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
            " d.views, length(d.content) AS size, d.created_at, d.updated_at, d.doc_type, d.html_page_id,"
            " b.name AS base_name"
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


@router.get("/knowledge/docs/brief")
async def list_doc_briefs(q: str = "", limit: int = 500):
    """供 @ 引用使用的轻量文档列表：仅按标题检索并返回标题与所属知识库。"""
    harness = await get_harness()
    await _ensure(harness.storage)
    clauses: list[str] = [_live("d")]
    params: list[Any] = []
    query = (q or "").strip()
    if query:
        clauses.append("d.title LIKE ?")
        params.append(f"%{query}%")
    where = " WHERE " + " AND ".join(clauses)
    limit = max(1, min(int(limit or 500), 2000))
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT d.id, d.title, d.base_id, d.doc_type, d.html_page_id, b.name AS base_name"
            " FROM kb_docs d LEFT JOIN kb_bases b ON b.id=d.base_id"
            f"{where} ORDER BY d.pinned DESC, d.updated_at DESC LIMIT ?",
            [*params, limit],
        ) as cursor:
            items = [dict(row) for row in await cursor.fetchall()]
    for item in items:
        item["title"] = item.get("title") or "未命名文档"
        item["base_id"] = item.get("base_id") or ""
        item["base_name"] = item.get("base_name") or ""
    return ok({"total": len(items), "docs": items})


@router.get("/knowledge/docs/{doc_id}")
async def get_doc(doc_id: str):
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT d.id, d.base_id, d.folder_id, d.parent_doc_id, d.title, d.content, d.summary, d.tags, d.pinned,"
            " d.starred, d.views, d.viewed_at, d.created_at, d.updated_at, d.updated_at AS updated,"
            " d.is_template, d.settings, d.owner, d.last_editor, d.doc_type, d.html_page_id,"
            " b.name AS base_name, b.color AS base_color, f.name AS folder_name, p.title AS parent_doc_title"
            " FROM kb_docs d LEFT JOIN kb_bases b ON b.id=d.base_id"
            " LEFT JOIN kb_folders f ON f.id=d.folder_id"
            f" LEFT JOIN kb_docs p ON p.id=d.parent_doc_id WHERE d.id=? AND {_live('d')}",
            (doc_id,),
        ) as cursor:
            row = await cursor.fetchone()
        async with db.execute(
            "SELECT count(*) AS n FROM kb_comments WHERE doc_id=? AND resolved=0", (doc_id,)
        ) as cursor:
            open_comments = int((await cursor.fetchone())[0])
        async with db.execute(
            "SELECT count(*) AS n FROM kb_doc_versions WHERE doc_id=?", (doc_id,)
        ) as cursor:
            version_count = int((await cursor.fetchone())[0])
        html_row = None
        if row and (row["doc_type"] or "") == "html_page" and row["html_page_id"]:
            async with db.execute(
                "SELECT id, title, description, base_id, folder_id, parent_doc_id, doc_id, size, source, created_at, updated_at"
                " FROM kb_html_pages WHERE id=?",
                (row["html_page_id"],),
            ) as cursor:
                found = await cursor.fetchone()
                html_row = dict(found) if found else None
    if not row:
        return fail("文档不存在", 404)
    doc = dict(row)
    doc["tags"] = _tags_list(doc.get("tags"))
    doc["pinned"] = bool(doc.get("pinned"))
    doc["starred"] = bool(doc.get("starred"))
    doc["is_template"] = bool(doc.get("is_template"))
    doc["settings"] = _settings_dict(doc.get("settings"))
    doc["base_name"] = doc.get("base_name") or ""
    doc["base_color"] = doc.get("base_color") or ""
    doc["folder_name"] = doc.get("folder_name") or ""
    doc["owner"] = doc.get("owner") or ""
    doc["last_editor"] = doc.get("last_editor") or ""
    doc["open_comments"] = open_comments
    doc["version_count"] = version_count
    doc["doc_type"] = doc.get("doc_type") or ""
    doc["html_page_id"] = doc.get("html_page_id") or ""
    if html_row:
        html_row["view_url"] = f"/api/knowledge/html-pages/{html_row['id']}/view"
        html_row["content_url"] = f"/api/knowledge/html-pages/{html_row['id']}/raw"
        html_row["source_url"] = f"/api/knowledge/html-pages/{html_row['id']}/source"
    doc["html_page"] = html_row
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
        async with db.execute(f"SELECT * FROM kb_docs WHERE id=? AND {_live()}", (doc_id,)) as cursor:
            current = await cursor.fetchone()
        if not current:
            return fail("文档不存在", 404)
        async with db.execute(
            "SELECT id, base_id, folder_id, title, summary, tags, pinned, starred, updated_at"
            f" FROM kb_docs WHERE id<>? AND {_live()} ORDER BY updated_at DESC LIMIT 400",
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
            "SELECT id, doc_id, title, tags, label, author, length(content) AS size, created_at"
            " FROM kb_doc_versions WHERE doc_id=? ORDER BY created_at DESC LIMIT 60",
            (doc_id,),
        ) as cursor:
            versions = [dict(row) for row in await cursor.fetchall()]
    for version in versions:
        version["tags"] = _tags_list(version.get("tags"))
        version["label"] = version.get("label") or ""
        version["author"] = version.get("author") or ""
    return ok({"versions": versions})


@router.post("/knowledge/docs/{doc_id}/versions")
async def save_version(doc_id: str, body: VersionBody):
    """把当前内容另存为一个带名称的版本。"""
    harness = await get_harness()
    await _ensure(harness.storage)
    doc = await _doc_row(harness.storage, doc_id)
    if not doc:
        return fail("文档不存在", 404)
    version_id = await _snapshot(
        harness.storage,
        doc,
        label=body.label.strip() or "手动保存",
        author=body.author.strip(),
        force=True,
    )
    return ok({"id": version_id, "doc_id": doc_id}, "已另存为版本")


@router.get("/knowledge/docs/{doc_id}/versions/{version_id}")
async def get_version(doc_id: str, version_id: str):
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT id, doc_id, title, content, tags, label, author, created_at"
            " FROM kb_doc_versions WHERE id=? AND doc_id=?",
            (version_id, doc_id),
        ) as cursor:
            row = await cursor.fetchone()
    if not row:
        return fail("版本不存在", 404)
    version = dict(row)
    version["tags"] = _tags_list(version.get("tags"))
    version["label"] = version.get("label") or ""
    version["author"] = version.get("author") or ""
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
        async with db.execute(f"SELECT * FROM kb_docs WHERE id=? AND {_live()}", (doc_id,)) as cursor:
            current = await cursor.fetchone()
    if not version:
        return fail("版本不存在", 404)
    if not current:
        return fail("文档不存在", 404)
    version = dict(version)
    await _snapshot(harness.storage, dict(current), force=True, label="恢复前自动备份")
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


@router.post("/knowledge/docs/{doc_id}/rollback")
async def rollback_doc(doc_id: str):
    """回退到上一个内容不同的历史版本，并自动备份当前内容。"""
    harness = await get_harness()
    await _ensure(harness.storage)
    doc = await _doc_row(harness.storage, doc_id)
    if not doc:
        return fail("文档不存在", 404)
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT * FROM kb_doc_versions WHERE doc_id=? ORDER BY created_at DESC, rowid DESC LIMIT 60",
            (doc_id,),
        ) as cursor:
            versions = [dict(row) for row in await cursor.fetchall()]
    current_title = doc.get("title") or ""
    current_content = doc.get("content") or ""
    target = None
    for version in versions:
        if (version.get("title") or "") != current_title or (version.get("content") or "") != current_content:
            target = version
            break
    if not target:
        return fail("暂无可回退的历史版本", 400)
    await _snapshot(harness.storage, doc, force=True, label="回退前自动备份")
    now = _now()
    content = target.get("content") or ""
    title = target.get("title") or current_title or "未命名文档"
    async with harness.storage.connect() as db:
        await db.execute(
            "UPDATE kb_docs SET title=?, content=?, summary=?, tags=?, updated_at=? WHERE id=?",
            (title, content, _summary(content), target.get("tags", ""), now, doc_id),
        )
        await db.commit()
    await _touch_base(harness.storage, doc.get("base_id") or "")
    return ok(
        {
            "id": doc_id,
            "title": title,
            "version_id": target.get("id", ""),
            "label": target.get("label") or "",
        },
        "已回退到上一版本",
    )


@router.get("/knowledge/docs/{doc_id}/download")
async def download_doc(doc_id: str):
    from fastapi import Response

    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute(
            f"SELECT title, content FROM kb_docs WHERE id=? AND {_live()}", (doc_id,)
        ) as cursor:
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
    owner: str = "",
    is_template: bool = False,
    doc_type: str = "",
    html_page_id: str = "",
):
    content = (content or "")[:MAX_DOC_CHARS]
    base_id = (base_id or "").strip()
    harness = await get_harness()
    await _ensure(harness.storage)
    if base_id and not await _get_base(harness.storage, base_id):
        return None, "知识库不存在"
    folder_id = (folder_id or "").strip()
    if base_id == "":
        folder_id = ""
    elif folder_id and not await _get_folder(harness.storage, folder_id, base_id):
        folder_id = ""
    parent_doc_id = (parent_doc_id or "").strip()
    if parent_doc_id:
        async with harness.storage.connect() as db:
            async with db.execute(
                f"SELECT id, base_id, folder_id FROM kb_docs WHERE id=? AND {_live()}", (parent_doc_id,)
            ) as cursor:
                parent = await cursor.fetchone()
        if not parent or (parent["base_id"] or "") != base_id:
            parent_doc_id = ""
        elif not folder_id:
            folder_id = (parent["folder_id"] or "") if base_id else ""
    doc_id = "doc_" + uuid.uuid4().hex[:12]
    now = _now()
    clean_title = (title or "").strip()[:200] or _summary(content, 40) or "未命名文档"
    clean_owner = (owner or "").strip()[:60]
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
            " sort, created_at, updated_at, owner, last_editor, is_template, doc_type, html_page_id)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,0,?,?,?,?,?,?,?,?)",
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
                clean_owner,
                clean_owner,
                1 if is_template else 0,
                doc_type or "",
                html_page_id or "",
            ),
        )
        if base_id:
            await db.execute("UPDATE kb_bases SET updated_at=? WHERE id=?", (now, base_id))
        await db.commit()
    return {"id": doc_id, "base_id": base_id, "title": clean_title, "size": len(content), "parent_doc_id": parent_doc_id, "doc_type": doc_type or "", "html_page_id": html_page_id or ""}, None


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
        body.owner,
        body.is_template,
    )
    if not doc:
        return fail(error or "入库失败", 400)
    return ok(doc, "已入库")


@router.post("/knowledge/docs/text")
async def add_doc_text_standalone(body: DocCreateBody):
    """创建文档；base_id 留空时创建不属于任何知识库的独立文档。"""
    doc, error = await _create_doc(
        body.base_id,
        body.title,
        body.content,
        body.tags,
        body.pinned,
        body.starred,
        body.folder_id,
        body.parent_doc_id,
        body.owner,
        body.is_template,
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


@router.post("/knowledge/docs")
async def add_doc_file_any(
    file: UploadFile = File(...),
    title: str = Form(""),
    base_id: str = Form(""),
):
    """导入文件为文档；base_id 留空时导入为独立文档。"""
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
        async with db.execute(f"SELECT * FROM kb_docs WHERE id=? AND {_live()}", (doc_id,)) as cursor:
            row = await cursor.fetchone()
    if not row:
        return fail("文档不存在", 404)
    doc = dict(row)
    source_base = doc["base_id"] or ""
    base_id = source_base
    base_changed = False
    if body.base_id is not None:
        candidate_base = (body.base_id or "").strip()
        if candidate_base != base_id:
            if candidate_base and not await _get_base(harness.storage, candidate_base):
                return fail("目标知识库不存在", 400)
            base_id = candidate_base
            base_changed = True
    content = doc["content"] if body.content is None else body.content[:MAX_DOC_CHARS]
    title = doc["title"] if body.title is None else ((body.title or "").strip()[:200] or "未命名文档")
    tags = doc.get("tags", "") if body.tags is None else _clean_tags(body.tags)
    pinned = int(doc.get("pinned") or 0) if body.pinned is None else (1 if body.pinned else 0)
    starred = int(doc.get("starred") or 0) if body.starred is None else (1 if body.starred else 0)
    is_template = int(doc.get("is_template") or 0) if body.is_template is None else (1 if body.is_template else 0)
    settings = doc.get("settings") or "" if body.settings is None else _settings_text(body.settings)
    owner = doc.get("owner") or "" if body.owner is None else (body.owner or "").strip()[:60]
    editor = doc.get("last_editor") or "" if body.editor is None else (body.editor or "").strip()[:60]
    parent_doc_id = doc.get("parent_doc_id") or ""
    candidate_parent: str | None = None
    if body.parent_doc_id is not None:
        candidate_parent = (body.parent_doc_id or "").strip()
    elif base_changed:
        candidate_parent = parent_doc_id
    if candidate_parent is not None:
        if candidate_parent:
            async with harness.storage.connect() as db:
                async with db.execute(
                    f"SELECT id, base_id, folder_id FROM kb_docs WHERE id=? AND {_live()}", (candidate_parent,)
                ) as cursor:
                    target = await cursor.fetchone()
            if not target or (target["base_id"] or "") != base_id:
                if body.parent_doc_id is not None:
                    return fail("目标父文档不存在", 400)
                candidate_parent = ""
            elif candidate_parent == doc_id or await _doc_would_cycle(
                harness.storage, doc_id, base_id, candidate_parent
            ):
                return fail("不能把文档移动到自身或其子文档下", 400)
            else:
                parent_doc_id = candidate_parent
        else:
            parent_doc_id = ""
        if candidate_parent == "" and parent_doc_id:
            parent_doc_id = ""
    if body.folder_id is None:
        folder_id = (doc.get("folder_id") or "") if not base_changed else ""
    else:
        folder_id = (body.folder_id or "").strip()
    if base_id == "":
        folder_id = ""
    elif folder_id and not await _get_folder(harness.storage, folder_id, base_id):
        folder_id = ""
    if parent_doc_id and body.folder_id is None:
        async with harness.storage.connect() as db:
            async with db.execute("SELECT folder_id FROM kb_docs WHERE id=?", (parent_doc_id,)) as cursor:
                parent_row = await cursor.fetchone()
        folder_id = ((parent_row["folder_id"] or "") if parent_row else folder_id) if base_id else ""
    content_changed = content != doc["content"] or title != doc["title"]
    if content_changed:
        await _snapshot(harness.storage, doc)
    now = _now()
    async with harness.storage.connect() as db:
        await db.execute(
            "UPDATE kb_docs SET base_id=?, folder_id=?, parent_doc_id=?, title=?, content=?, summary=?, tags=?, pinned=?,"
            " starred=?, is_template=?, settings=?, owner=?, last_editor=?, updated_at=? WHERE id=?",
            (
                base_id,
                folder_id,
                parent_doc_id,
                title,
                content,
                _summary(content),
                tags,
                pinned,
                starred,
                is_template,
                settings,
                owner,
                editor,
                now,
                doc_id,
            ),
        )
        if base_id:
            await db.execute("UPDATE kb_bases SET updated_at=? WHERE id=?", (now, base_id))
        if source_base and source_base != base_id:
            await db.execute("UPDATE kb_bases SET updated_at=? WHERE id=?", (now, source_base))
        await db.commit()
    if base_changed:
        await _sync_subtree_location(harness.storage, doc_id, base_id, folder_id)
    elif parent_doc_id != (doc.get("parent_doc_id") or ""):
        await _update_subtree_folder(harness.storage, doc_id, base_id, folder_id)
    return ok(
        {
            "id": doc_id,
            "base_id": base_id,
            "folder_id": folder_id,
            "parent_doc_id": parent_doc_id,
            "title": title,
            "size": len(content),
            "is_template": bool(is_template),
            "settings": _settings_dict(settings),
            "last_editor": editor,
        },
        "已保存",
    )


@router.post("/knowledge/docs/{doc_id}/duplicate")
async def duplicate_doc(doc_id: str):
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute(f"SELECT * FROM kb_docs WHERE id=? AND {_live()}", (doc_id,)) as cursor:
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
            " sort, created_at, updated_at, owner, last_editor, doc_type, html_page_id)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,0,?,?,?,?,?,?,?)",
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
                doc.get("owner") or "",
                doc.get("last_editor") or "",
                doc.get("doc_type") or "",
                doc.get("html_page_id") or "",
            ),
        )
        await db.execute("UPDATE kb_bases SET updated_at=? WHERE id=?", (now, doc["base_id"]))
        await db.commit()
    return ok({"id": new_id, "title": doc["title"], "base_id": doc["base_id"]}, "已复制")


@router.delete("/knowledge/docs/{doc_id}")
async def delete_doc(doc_id: str):
    """永久删除文档（回收站中的「彻底删除」也走这里）。"""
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
        await db.execute("DELETE FROM kb_comments WHERE doc_id=?", (doc_id,))
        await db.execute("DELETE FROM kb_docs WHERE id=?", (doc_id,))
        await db.commit()
    if row:
        await _touch_base(harness.storage, row["base_id"])
    return ok({"id": doc_id}, "已删除")


@router.post("/knowledge/docs/{doc_id}/trash")
async def trash_doc(doc_id: str):
    """把文档及其子页面移入回收站（可恢复）。"""
    harness = await get_harness()
    await _ensure(harness.storage)
    doc = await _doc_row(harness.storage, doc_id)
    if not doc:
        return fail("文档不存在", 404)
    ids = [doc_id, *await _descendant_doc_ids(harness.storage, doc_id)]
    now = _now()
    async with harness.storage.connect() as db:
        for item in ids:
            await db.execute(
                "UPDATE kb_docs SET deleted_at=? WHERE id=? AND (deleted_at IS NULL OR deleted_at='')",
                (now, item),
            )
        await db.commit()
    await _touch_base(harness.storage, doc["base_id"])
    return ok({"id": doc_id, "ids": ids, "deleted_at": now}, "已移入回收站")


@router.post("/knowledge/docs/{doc_id}/restore")
async def restore_doc(doc_id: str):
    harness = await get_harness()
    await _ensure(harness.storage)
    doc = await _doc_row(harness.storage, doc_id, live_only=False)
    if not doc:
        return fail("文档不存在", 404)
    ids = [doc_id, *await _descendant_doc_ids(harness.storage, doc_id)]
    async with harness.storage.connect() as db:
        for item in ids:
            await db.execute("UPDATE kb_docs SET deleted_at='' WHERE id=?", (item,))
        await db.commit()
    await _touch_base(harness.storage, doc["base_id"])
    return ok({"id": doc_id, "ids": ids}, "已恢复")


@router.get("/knowledge/trash")
async def list_trash(limit: int = 200):
    harness = await get_harness()
    await _ensure(harness.storage)
    limit = max(1, min(int(limit or 200), 500))
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT d.id, d.base_id, d.title, d.summary, d.deleted_at, d.updated_at, b.name AS base_name"
            " FROM kb_docs d LEFT JOIN kb_bases b ON b.id=d.base_id"
            " WHERE d.deleted_at IS NOT NULL AND d.deleted_at<>''"
            " ORDER BY d.deleted_at DESC LIMIT ?",
            (limit,),
        ) as cursor:
            items = [dict(row) for row in await cursor.fetchall()]
    for item in items:
        item["summary"] = item.get("summary") or ""
    return ok({"total": len(items), "docs": items})


@router.delete("/knowledge/trash")
async def empty_trash():
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT id FROM kb_docs WHERE deleted_at IS NOT NULL AND deleted_at<>''"
        ) as cursor:
            ids = [row["id"] for row in await cursor.fetchall()]
    await _purge_docs(harness.storage, ids)
    return ok({"purged": len(ids)}, "回收站已清空")


@router.post("/knowledge/search")
async def search(body: SearchBody):
    hits, terms, took_ms, total = await search_documents(body.query, body.base_ids or None, limit=body.limit)
    return ok({"total": total, "hits": hits, "terms": terms, "took_ms": took_ms})


@router.get("/knowledge/templates")
async def list_templates(limit: int = 60):
    harness = await get_harness()
    await _ensure(harness.storage)
    limit = max(1, min(int(limit or 60), 200))
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT d.id, d.base_id, d.title, d.summary, d.content, d.updated_at, b.name AS base_name"
            " FROM kb_docs d LEFT JOIN kb_bases b ON b.id=d.base_id"
            f" WHERE d.is_template=1 AND {_live('d')} ORDER BY d.updated_at DESC LIMIT ?",
            (limit,),
        ) as cursor:
            items = [dict(row) for row in await cursor.fetchall()]
    for item in items:
        item["summary"] = item.get("summary") or _summary(item.get("content") or "")
    return ok({"total": len(items), "templates": items})


@router.get("/knowledge/docs/{doc_id}/comments")
async def list_comments(doc_id: str):
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT * FROM kb_comments WHERE doc_id=? ORDER BY created_at ASC", (doc_id,)
        ) as cursor:
            rows = [dict(row) for row in await cursor.fetchall()]
    comments = [_comment_out(row) for row in rows]
    return ok(
        {
            "comments": comments,
            "total": len(comments),
            "open": sum(1 for item in comments if not item["resolved"]),
        }
    )


@router.post("/knowledge/docs/{doc_id}/comments")
async def create_comment(doc_id: str, body: CommentBody):
    harness = await get_harness()
    await _ensure(harness.storage)
    if not await _doc_row(harness.storage, doc_id):
        return fail("文档不存在", 404)
    content = (body.content or "").strip()[:4000]
    if not content:
        return fail("评论内容不能为空", 400)
    comment_id = "cmt_" + uuid.uuid4().hex[:12]
    now = _now()
    async with harness.storage.connect() as db:
        await db.execute(
            "INSERT INTO kb_comments(id, doc_id, quote, content, author, resolved, resolved_at, replies, created_at, updated_at)"
            " VALUES (?,?,?,?,?,0,'','[]',?,?)",
            (
                comment_id,
                doc_id,
                (body.quote or "").strip()[:600],
                content,
                (body.author or "").strip()[:60],
                now,
                now,
            ),
        )
        await db.commit()
        async with db.execute("SELECT * FROM kb_comments WHERE id=?", (comment_id,)) as cursor:
            row = await cursor.fetchone()
    return ok(_comment_out(dict(row)), "已评论")


@router.put("/knowledge/comments/{comment_id}")
async def update_comment(comment_id: str, body: CommentUpdateBody):
    if not _COMMENT_ID_RE.fullmatch(comment_id or ""):
        return fail("评论不存在", 404)
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute("SELECT * FROM kb_comments WHERE id=?", (comment_id,)) as cursor:
            row = await cursor.fetchone()
    if not row:
        return fail("评论不存在", 404)
    current = dict(row)
    content = current["content"] if body.content is None else (body.content or "").strip()[:4000]
    if not content:
        return fail("评论内容不能为空", 400)
    resolved = bool(current.get("resolved")) if body.resolved is None else bool(body.resolved)
    resolved_at = current.get("resolved_at") or ""
    if body.resolved is not None:
        resolved_at = _now() if resolved else ""
    replies = _replies_list(current.get("replies"))
    if body.reply is not None and body.reply.strip():
        replies.append(
            {
                "id": "rpl_" + uuid.uuid4().hex[:8],
                "content": body.reply.strip()[:4000],
                "author": (body.author or "").strip()[:60],
                "created_at": _now(),
            }
        )
    now = _now()
    async with harness.storage.connect() as db:
        await db.execute(
            "UPDATE kb_comments SET content=?, resolved=?, resolved_at=?, replies=?, updated_at=? WHERE id=?",
            (content, 1 if resolved else 0, resolved_at, json.dumps(replies, ensure_ascii=False), now, comment_id),
        )
        await db.commit()
        async with db.execute("SELECT * FROM kb_comments WHERE id=?", (comment_id,)) as cursor:
            updated = await cursor.fetchone()
    return ok(_comment_out(dict(updated)), "已更新")


@router.delete("/knowledge/comments/{comment_id}")
async def delete_comment(comment_id: str):
    if not _COMMENT_ID_RE.fullmatch(comment_id or ""):
        return fail("评论不存在", 404)
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        await db.execute("DELETE FROM kb_comments WHERE id=?", (comment_id,))
        await db.commit()
    return ok({"id": comment_id}, "已删除评论")


@router.get("/knowledge/sync/{sync_id}")
async def get_sync_block(sync_id: str):
    if not _SYNC_ID_RE.fullmatch(sync_id or ""):
        return fail("同步块不存在", 404)
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute("SELECT id, content, updated_at FROM kb_sync_blocks WHERE id=?", (sync_id,)) as cursor:
            row = await cursor.fetchone()
    if not row:
        return ok({"id": sync_id, "content": "", "updated_at": "", "missing": True})
    return ok({"id": sync_id, "content": row["content"] or "", "updated_at": row["updated_at"] or ""})


@router.put("/knowledge/sync/{sync_id}")
async def put_sync_block(sync_id: str, body: SyncBody):
    if not _SYNC_ID_RE.fullmatch(sync_id or ""):
        return fail("同步块不存在", 404)
    harness = await get_harness()
    await _ensure(harness.storage)
    content = (body.content or "")[:MAX_DOC_CHARS]
    now = _now()
    async with harness.storage.connect() as db:
        await db.execute(
            "INSERT INTO kb_sync_blocks(id, content, updated_at) VALUES (?,?,?)"
            " ON CONFLICT(id) DO UPDATE SET content=excluded.content, updated_at=excluded.updated_at",
            (sync_id, content, now),
        )
        await db.commit()
    return ok({"id": sync_id, "content": content, "updated_at": now}, "已同步")


@router.post("/knowledge/assets")
async def upload_asset(file: UploadFile = File(...)):
    data = await file.read(MAX_ASSET_BYTES + 1)
    if not data:
        return fail("文件为空", 400)
    if len(data) > MAX_ASSET_BYTES:
        return fail("文件过大（上限 25MB）", 400)
    harness = await get_harness()
    await _ensure(harness.storage)
    asset_id = "ast_" + uuid.uuid4().hex[:12]
    name = re.sub(r'[\\/:*?"<>|\r\n]+', "_", file.filename or "file").strip()[:100] or "file"
    folder = Path(harness.storage.db_path).parent / "kb_assets"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{asset_id}_{name}"
    target.write_bytes(data)
    mime = (file.content_type or "application/octet-stream").split(";")[0].strip()[:80]
    async with harness.storage.connect() as db:
        await db.execute(
            "INSERT INTO kb_assets(id, name, mime, size, path, created_at) VALUES (?,?,?,?,?,?)",
            (asset_id, name, mime, len(data), str(target), _now()),
        )
        await db.commit()
    return ok(
        {
            "id": asset_id,
            "name": name,
            "mime": mime,
            "size": len(data),
            "url": f"/api/knowledge/assets/{asset_id}",
        },
        "已上传",
    )


@router.get("/knowledge/assets/{asset_id}")
async def get_asset(asset_id: str):
    if not _ASSET_ID_RE.fullmatch(asset_id or ""):
        return fail("附件不存在", 404)
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute("SELECT name, mime, path FROM kb_assets WHERE id=?", (asset_id,)) as cursor:
            row = await cursor.fetchone()
    if not row:
        return fail("附件不存在", 404)
    path = Path(row["path"] or "")
    if not path.is_file():
        return fail("附件已丢失", 404)
    return FileResponse(
        path,
        media_type=row["mime"] or "application/octet-stream",
        filename=row["name"] or asset_id,
        content_disposition_type="inline",
        headers={"Content-Security-Policy": _ASSET_CSP, "X-Content-Type-Options": "nosniff"},
    )


_AI_SYSTEM = (
    "你是豪源知识库里的写作助手。用户会给你一篇文档或一段选中文字，请严格按指令完成任务。"
    "直接输出结果本身，不要寒暄、不要复述指令、不要输出多余的前缀或解释。"
    "输出使用简体中文（翻译任务除外），保留原有的 Markdown 结构（如标题、列表、代码块）。"
)

_AI_INSTRUCTIONS = {
    "summarize": "请为这篇文档写一份结构化摘要：先用一句话概括核心结论，再列出 3-5 个要点。",
    "outline": "请为这篇文档生成一份层级清晰的大纲（使用 Markdown 列表）。",
    "todos": "请从这篇文档中提取所有可执行的待办事项，输出为 Markdown 任务清单（- [ ] 事项）。",
    "polish": "请润色下面这段文字，使其更通顺、专业、易读，保持原意与信息不变，只输出润色后的文字。",
    "expand": "请在保持原意的前提下扩写下面这段文字，补充必要的细节与逻辑，只输出扩写后的文字。",
    "shorten": "请精简下面这段文字，保留关键信息，去掉冗余表达，只输出精简后的文字。",
    "continue": "请顺着下面这段文字的语气与逻辑自然续写，只输出续写的内容，不要重复原文。",
    "explain": "请用通俗的语言解释下面这段文字的含义与要点。",
    "translate": "请把下面这段文字翻译成{language}，保持原有的 Markdown 结构，只输出译文。",
    "title": "请为这篇文档拟 3 个简洁准确的标题，每行一个，不要编号。",
    "ask": "请结合这篇文档回答用户的问题；如果文档中没有相关信息，请如实说明并给出你的建议。",
}

_AI_SELECTION_ACTIONS = {"polish", "expand", "shorten", "continue", "explain", "translate"}


async def _prepare_ai(body: AiBody) -> tuple[dict[str, Any] | None, str | None, int]:
    action = (body.action or "ask").strip().lower()
    if action not in _AI_INSTRUCTIONS:
        return None, "不支持的操作", 400
    harness = await get_harness()
    await _ensure(harness.storage)
    doc_title = ""
    doc_content = (body.content or "").strip()
    if body.doc_id:
        doc = await _doc_row(harness.storage, body.doc_id)
        if doc:
            doc_title = doc.get("title") or ""
            if not doc_content:
                doc_content = doc.get("content") or ""
    selection = (body.selection or "").strip()[:AI_SELECTION_CHARS]
    if action in _AI_SELECTION_ACTIONS and not selection:
        return None, "请先选中一段文字", 400
    if action == "ask" and not (body.question or "").strip():
        return None, "请输入问题", 400
    instruction = _AI_INSTRUCTIONS[action].format(language=(body.language or "英语").strip()[:20])
    parts = [instruction]
    if action in _AI_SELECTION_ACTIONS:
        parts.append("【选中文字】\n" + selection)
        if doc_title:
            parts.append("（来自文档《" + doc_title + "》）")
    else:
        if doc_title:
            parts.append("【文档标题】" + doc_title)
        if doc_content:
            counts = _diagram_counts(doc_content)
            diagram_text = _diagram_summary(counts)
            if diagram_text:
                parts.append(
                    f"【内含图表】{diagram_text}，已转换为结构化文本（节点/连线/层级），请结合这些关系完成问答与写作任务。"
                )
            parts.append("【文档正文】\n" + to_ai_markdown(doc_content)[:AI_CONTEXT_CHARS])
        else:
            parts.append("（文档正文为空）")
        if action == "ask":
            parts.append("【用户问题】" + (body.question or "").strip()[:2000])
    provider, model = resolve(None, None)
    conf = PROVIDERS.get(provider)
    configured = bool(conf and conf.api_key)
    return (
        {
            "harness": harness,
            "action": action,
            "provider": provider,
            "model": model,
            "configured": configured,
            "messages": [
                {"role": "system", "content": _AI_SYSTEM},
                {"role": "user", "content": "\n\n".join(parts)},
            ],
        },
        None,
        200,
    )


@router.post("/knowledge/ai")
async def knowledge_ai(body: AiBody):
    prepared, error, code = await _prepare_ai(body)
    if not prepared:
        return fail(error or "请求失败", code)
    harness = prepared["harness"]
    provider = prepared["provider"]
    model = prepared["model"]
    action = prepared["action"]
    try:
        text = await harness.gateway.complete_text(
            provider,
            model,
            prepared["messages"],
            thinking="off",
        )
    except Exception as exc:
        return fail(f"AI 暂不可用：{type(exc).__name__}", 502)
    return ok(
        {
            "action": action,
            "text": text,
            "provider": provider,
            "model": model,
            "mock": not prepared["configured"],
        }
    )


@router.post("/knowledge/ai/stream")
async def knowledge_ai_stream(body: AiBody):
    prepared, error, code = await _prepare_ai(body)
    if not prepared:
        return fail(error or "请求失败", code)
    harness = prepared["harness"]
    provider = prepared["provider"]
    model = prepared["model"]
    action = prepared["action"]
    mock = not prepared["configured"]
    messages = prepared["messages"]

    async def generator():
        def frame(event: str, payload: dict[str, Any]) -> str:
            return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

        yield frame(
            "meta",
            {"type": "meta", "action": action, "provider": provider, "model": model, "mock": mock},
        )
        parts: list[str] = []
        try:
            async for event in harness.gateway.stream(
                provider, model, messages, tools=None, thinking="off"
            ):
                etype = event.get("type")
                if etype == "delta":
                    text = str(event.get("text") or "")
                    if text:
                        parts.append(text)
                        yield frame("delta", {"type": "delta", "text": text})
                elif etype == "message":
                    content = str((event.get("message") or {}).get("content") or "")
                    if content and not parts:
                        parts.append(content)
                        yield frame("delta", {"type": "delta", "text": content})
        except Exception as exc:
            yield frame("error", {"type": "error", "message": f"AI 暂不可用：{type(exc).__name__}"})
            return
        yield frame(
            "done",
            {
                "type": "done",
                "action": action,
                "text": "".join(parts).strip(),
                "provider": provider,
                "model": model,
                "mock": mock,
            },
        )

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# AI 输出的 HTML 页面：独立文件目录 + 知识库链接记录
# ---------------------------------------------------------------------------

DEFAULT_BASE_ID = "kb_default"
DEFAULT_BASE_NAME = "默认知识库"
_HTML_FENCE_RE = re.compile(r"```(?:html|htm)?[ \t]*\r?\n(.*?)```", re.S | re.I)
_HTML_DOC_RE = re.compile(r"(?is)(<!DOCTYPE\s+html.*?</html>|<html[\s>].*?</html>)")
_HTML_TITLE_RE = re.compile(r"(?is)<title[^>]*>(.*?)</title>")
_HTML_H1_RE = re.compile(r"(?is)<h1[^>]*>(.*?)</h1>")
_HTML_TAG_RE = re.compile(r"(?s)<[^>]+>")


def _html_pages_dir() -> Path:
    path = HTML_PAGES_DIR
    path.mkdir(parents=True, exist_ok=True)
    return path


def _html_page_path(page_id: str) -> Path:
    return _html_pages_dir() / f"{page_id}.html"


def _html_plain(text: str, size: int = 200) -> str:
    value = _HTML_TAG_RE.sub(" ", text or "")
    value = html.unescape(value)
    value = _WS_RE.sub(" ", value).strip()
    return value[:size]


def extract_html(text: str) -> str:
    """从 AI 回复中提取完整的 HTML 页面代码（优先 ```html 代码块）。"""
    raw = (text or "").strip()
    if not raw:
        return ""
    blocks = [m.group(1).strip() for m in _HTML_FENCE_RE.finditer(raw) if m.group(1).strip()]
    for block in blocks:
        if re.search(r"(?i)<!doctype\s+html|<html[\s>]|<body[\s>]", block):
            return block
    for block in blocks:
        if re.search(r"(?i)<(div|section|main|style|script|table|h1|p)[\s>]", block):
            return block
    match = _HTML_DOC_RE.search(raw)
    if match:
        return match.group(1).strip()
    if re.search(r"(?i)<(?:!doctype\s+html|html|body|main|section|div|style)\b", raw):
        return raw
    return ""


def is_valid_html_document(html_text: str) -> bool:
    raw = (html_text or "").strip()
    if len(raw) < 80:
        return False
    if not re.search(r"(?i)<!doctype\s+html|<html[\s>]", raw):
        return False
    if not re.search(r"(?i)</html>", raw):
        return False
    return bool(re.search(r"(?i)<(?:body|main|section|article|div|h1|p)[\s>]", raw))


def strip_html_code_blocks(text: str) -> str:
    """去掉回复中的 ```html 代码块，聊天里只保留简短说明，页面由结果卡片展示。"""
    value = _HTML_FENCE_RE.sub("", text or "")
    match = _HTML_DOC_RE.search(value)
    if match:
        value = value[: match.start()] + value[match.end() :]
    value = re.sub(r"\n{3,}", "\n\n", value).strip()
    return value


def _derive_html_title(html_text: str, fallback: str = "") -> str:
    for pattern in (_HTML_TITLE_RE, _HTML_H1_RE):
        match = pattern.search(html_text or "")
        if match:
            title = _html_plain(match.group(1), 120)
            if title:
                return title
    value = _WS_RE.sub(" ", (fallback or "")).strip()
    return value[:80]


_DEFAULT_PAGE_STYLE = (
    ":root{color-scheme:light}*{box-sizing:border-box}"
    "body{margin:0;background:#f6f8fa;color:#1f2328;font-family:system-ui,-apple-system,'Segoe UI',"
    "'Microsoft YaHei',sans-serif;line-height:1.75}"
    ".page{max-width:960px;margin:0 auto;padding:40px 24px 64px}"
    "h1,h2,h3,h4,h5,h6{margin:1.4em 0 .55em;line-height:1.3;color:#0f172a}"
    "h1{margin-top:0;font-size:2rem}h2{font-size:1.5rem;border-bottom:1px solid #d8dee4;padding-bottom:.25em}"
    "p,li{font-size:1rem}ul,ol{padding-left:1.5em}blockquote{margin:1em 0;padding:.55em 1em;"
    "border-left:4px solid #0969da;background:#fff;color:#57606a}"
    "code{font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:.92em;"
    "background:#eff1f3;padding:.12em .35em;border-radius:5px}"
    "pre{overflow:auto;padding:16px;border-radius:10px;background:#0d1117;color:#e6edf3}"
    "pre code{background:transparent;padding:0;color:inherit}"
    "a{color:#0969da;text-decoration:none}a:hover{text-decoration:underline}"
    "hr{border:0;border-top:1px solid #d8dee4;margin:1.6em 0}"
    "table{width:100%;border-collapse:collapse;margin:1em 0;background:#fff}"
    "th,td{border:1px solid #d0d7de;padding:8px 10px;text-align:left}th{background:#f6f8fa}"
)


def _md_inline(text: str) -> str:
    value = html.escape(text or "")
    value = re.sub(r"`([^`]+)`", r"<code>\1</code>", value)
    value = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", value)
    value = re.sub(r"__([^_]+)__", r"<strong>\1</strong>", value)
    value = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", value)
    value = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
        r'<a href="\2" target="_blank" rel="noopener">\1</a>',
        value,
    )
    return value


def _markdown_to_html(markdown_text: str) -> str:
    lines = (markdown_text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    paragraph: list[str] = []
    list_type = ""
    list_items: list[str] = []
    table_lines: list[str] = []
    in_code = False
    code_lines: list[str] = []

    def flush_paragraph() -> None:
        nonlocal paragraph
        if paragraph:
            joined = [item.strip() for item in paragraph if item.strip()]
            if joined:
                out.append("<p>" + "<br>".join(_md_inline(item) for item in joined) + "</p>")
            paragraph = []

    def flush_list() -> None:
        nonlocal list_type, list_items
        if list_type and list_items:
            out.append(
                f"<{list_type}>"
                + "".join(f"<li>{_md_inline(item)}</li>" for item in list_items)
                + f"</{list_type}>"
            )
        list_type = ""
        list_items = []

    def flush_table() -> None:
        nonlocal table_lines
        if not table_lines:
            return
        rows = [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in table_lines]
        has_header = (
            len(rows) >= 2
            and rows[1]
            and all(re.fullmatch(r":?-{2,}:?", cell or "") for cell in rows[1] if cell)
        )
        if has_header:
            header = rows[0]
            body_rows = [row for row in rows[2:] if any(cell.strip() for cell in row)]
            parts = ["<table><thead><tr>"]
            parts.extend(f"<th>{_md_inline(cell)}</th>" for cell in header)
            parts.append("</tr></thead><tbody>")
            for row in body_rows:
                parts.append("<tr>" + "".join(f"<td>{_md_inline(cell)}</td>" for cell in row) + "</tr>")
            parts.append("</tbody></table>")
            out.append("".join(parts))
        else:
            out.append("<p>" + "<br>".join(_md_inline(line) for line in table_lines) + "</p>")
        table_lines = []

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            if in_code:
                out.append("<pre><code>" + html.escape("\n".join(code_lines)) + "</code></pre>")
                code_lines = []
                in_code = False
            else:
                flush_paragraph()
                flush_list()
                flush_table()
                in_code = True
            continue
        if in_code:
            code_lines.append(line)
            continue
        if stripped.startswith("|") and stripped.endswith("|") and stripped.count("|") >= 2:
            flush_paragraph()
            flush_list()
            table_lines.append(stripped)
            continue
        if table_lines:
            flush_table()
        heading = re.match(r"^(#{1,6})\s+(.+)$", stripped)
        if heading:
            flush_paragraph()
            flush_list()
            level = len(heading.group(1))
            out.append(f"<h{level}>{_md_inline(heading.group(2))}</h{level}>")
            continue
        if re.fullmatch(r"(?:---|\*\*\*|___)\s*", stripped):
            flush_paragraph()
            flush_list()
            out.append("<hr>")
            continue
        if stripped.startswith(">"):
            flush_paragraph()
            flush_list()
            out.append("<blockquote>" + _md_inline(stripped.lstrip("> ").strip()) + "</blockquote>")
            continue
        unordered = re.match(r"^[-*+]\s+(.+)$", stripped)
        ordered = re.match(r"^\d+[.)]\s+(.+)$", stripped)
        if unordered or ordered:
            flush_paragraph()
            want = "ul" if unordered else "ol"
            if list_type and list_type != want:
                flush_list()
            list_type = want
            list_items.append((unordered or ordered).group(1).strip())
            continue
        if not stripped:
            flush_paragraph()
            flush_list()
            continue
        flush_list()
        paragraph.append(line)

    if in_code:
        out.append("<pre><code>" + html.escape("\n".join(code_lines)) + "</code></pre>")
    flush_paragraph()
    flush_list()
    flush_table()
    return "\n".join(out)


def _derive_markdown_title(content: str, fallback: str = "") -> str:
    for line in (content or "").splitlines():
        clean = line.strip()
        if not clean:
            continue
        heading = re.match(r"^#{1,6}\s+(.+)$", clean)
        if heading:
            title = _plain(heading.group(1))
            if title:
                return title[:80]
        if not clean.startswith(("```", "|", "---", "> ", "- ", "* ")):
            title = _plain(clean)
            if title:
                return title[:80]
    return _plain(fallback or "")[:80]


def _ensure_full_html_document(html_text: str, title: str = "") -> str:
    raw = (html_text or "").strip()
    if re.search(r"(?i)<!doctype\s+html", raw) and re.search(r"(?i)</html>", raw):
        return raw
    if re.search(r"(?i)<html[\s>]", raw) and re.search(r"(?i)</html>", raw):
        return raw
    fallback_title = _plain(title or "")[:120] or _derive_html_title(raw, "") or "AI 输出"
    body = raw or "<p></p>"
    return (
        "<!DOCTYPE html>\n<html lang=\"zh-CN\">\n<head>\n<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        f"<title>{html.escape(fallback_title)}</title>\n<style>{_DEFAULT_PAGE_STYLE}</style>\n"
        "</head>\n<body>\n<main class=\"page\">\n" + body + "\n</main>\n</body>\n</html>\n"
    )


def _fallback_html(content: str, title: str = "") -> str:
    clean_title = _plain(title or "")[:120] or _derive_markdown_title(content) or "AI 输出"
    body = _markdown_to_html(content)
    heading = ""
    if not re.match(r"\s*<h1[\s>]", body, re.I):
        heading = f"<h1>{html.escape(clean_title)}</h1>\n"
    return (
        "<!DOCTYPE html>\n<html lang=\"zh-CN\">\n<head>\n<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        f"<title>{html.escape(clean_title)}</title>\n<style>{_DEFAULT_PAGE_STYLE}</style>\n"
        "</head>\n<body>\n<main class=\"page\">\n" + heading + body + "\n</main>\n</body>\n</html>\n"
    )


async def ensure_default_base(storage) -> str:
    """未指定知识库时沿用知识库页面的「默认知识库」独立文档区（base_id=''）。

    这样 AI 输出会直接出现在知识库侧栏顶部「默认知识库」下，不会额外创建一个
    同名的知识库基底造成混淆。
    """
    await _ensure(storage)
    return ""


async def create_html_page(
    title: str,
    html_content: str,
    description: str = "",
    base_id: str = "",
    folder_id: str = "",
    parent_doc_id: str = "",
    source: str = "ai",
    session_id: str = "",
) -> tuple[dict[str, Any] | None, str | None]:
    harness = await get_harness()
    storage = harness.storage
    await _ensure(storage)
    base_id = (base_id or "").strip()
    if not base_id:
        base_id = await ensure_default_base(storage)
    elif not await _get_base(storage, base_id):
        return None, "知识库不存在"
    page_id = "hp_" + uuid.uuid4().hex[:12]
    now = _now()
    clean_title = (title or "").strip()[:200] or "HTML 页面"
    clean_desc = (description or "").strip()[:400] or _html_plain(html_content, 160)
    doc, error = await _create_doc(
        base_id,
        clean_title,
        f"hy-html://{page_id}",
        "",
        False,
        False,
        folder_id,
        parent_doc_id,
        "AI",
        False,
        "html_page",
        page_id,
    )
    if not doc:
        return None, error or "创建 HTML 页面记录失败"
    path = _html_page_path(page_id)
    try:
        path.write_text(html_content, encoding="utf-8")
    except OSError as exc:
        async with storage.connect() as db:
            await db.execute("DELETE FROM kb_docs WHERE id=?", (doc["id"],))
            await db.commit()
        return None, f"写入 HTML 文件失败: {exc}"
    try:
        async with storage.connect() as db:
            await db.execute(
                "INSERT INTO kb_html_pages(id, title, description, base_id, folder_id, parent_doc_id, doc_id,"
                " filename, size, source, session_id, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    page_id,
                    clean_title,
                    clean_desc,
                    base_id,
                    doc.get("folder_id") or "",
                    doc.get("parent_doc_id") or "",
                    doc["id"],
                    path.name,
                    len(html_content.encode("utf-8")),
                    (source or "ai")[:20],
                    (session_id or "")[:80],
                    now,
                    now,
                ),
            )
            settings = {"kind": "html_page", "html_page_id": page_id}
            await db.execute(
                "UPDATE kb_docs SET settings=? WHERE id=?",
                (_settings_text(settings), doc["id"]),
            )
            await db.commit()
    except Exception as exc:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        async with storage.connect() as db:
            await db.execute("DELETE FROM kb_docs WHERE id=?", (doc["id"],))
            await db.commit()
        return None, f"保存 HTML 页面元数据失败: {exc}"
    return {
        "id": page_id,
        "title": clean_title,
        "description": clean_desc,
        "base_id": base_id,
        "doc_id": doc["id"],
        "size": len(html_content.encode("utf-8")),
        "view_url": f"/api/knowledge/html-pages/{page_id}/view",
        "content_url": f"/api/knowledge/html-pages/{page_id}/raw",
        "source_url": f"/api/knowledge/html-pages/{page_id}/source",
        "created_at": now,
        "updated_at": now,
    }, None


def _html_page_out(row: dict[str, Any], base_name: str = "") -> dict[str, Any]:
    page_id = row["id"]
    return {
        "id": page_id,
        "title": row.get("title") or "HTML 页面",
        "description": row.get("description") or "",
        "base_id": row.get("base_id") or "",
        "base_name": base_name or row.get("base_name") or "",
        "folder_id": row.get("folder_id") or "",
        "parent_doc_id": row.get("parent_doc_id") or "",
        "doc_id": row.get("doc_id") or "",
        "size": int(row.get("size") or 0),
        "source": row.get("source") or "ai",
        "session_id": row.get("session_id") or "",
        "exists": _html_page_path(page_id).is_file(),
        "created_at": row.get("created_at") or "",
        "updated_at": row.get("updated_at") or "",
        "view_url": f"/api/knowledge/html-pages/{page_id}/view",
        "content_url": f"/api/knowledge/html-pages/{page_id}/raw",
        "source_url": f"/api/knowledge/html-pages/{page_id}/source",
    }


async def apply_ai_output(
    storage,
    output_spec: dict[str, Any] | None,
    content: str,
    session_id: str = "",
    user_text: str = "",
    session_title: str = "",
) -> dict[str, Any] | None:
    """在 AI 回复完成后按用户选择的 # 输出方式写入知识库或保存为 HTML 页面。"""
    spec = output_spec if isinstance(output_spec, dict) else {}
    mode = str(spec.get("mode") or "").strip().lower()
    if mode not in {"kb", "html"}:
        return None
    text = (content or "").strip()
    if not text:
        return None
    base_id = str(spec.get("base_id") or "").strip()
    folder_id = str(spec.get("folder_id") or "").strip()
    parent_doc_id = str(spec.get("parent_doc_id") or "").strip()
    if mode == "kb":
        if not base_id:
            base_id = await ensure_default_base(storage)
        title = str(spec.get("title") or "").strip()
        if not title:
            heading = ""
            for line in text.splitlines():
                clean = line.strip()
                if re.match(r"^#{1,6}\s+\S", clean):
                    heading = _plain(re.sub(r"^#{1,6}\s+", "", clean))
                    break
                if clean and not heading and not clean.startswith(("```", "|", "---", "> ", "- ", "* ")):
                    heading = _plain(clean)
            first_line = next((_plain(line) for line in text.splitlines() if line.strip()), "")
            generic = {"", "new task", "new coding task", "new conversation", "untitled", "新建任务", "新对话", "新会话", "未命名"}
            clean_session = (session_title or "").strip()
            if clean_session.lower() in generic:
                clean_session = ""
            title = (heading or first_line or _plain(user_text) or clean_session or "AI 回复")[:80]
        doc, error = await _create_doc(
            base_id,
            title,
            text,
            spec.get("tags") or "",
            False,
            False,
            folder_id,
            parent_doc_id,
            "AI",
            False,
        )
        if not doc:
            return {"mode": "kb", "ok": False, "error": error or "写入知识库失败"}
        return {
            "mode": "kb",
            "ok": True,
            "base_id": doc.get("base_id") or base_id,
            "doc_id": doc.get("id") or "",
            "title": doc.get("title") or title,
        }
    explicit_title = str(spec.get("title") or "").strip()
    fallback_title = _plain(user_text or session_title or "")[:80]
    html_text = extract_html(text)
    if html_text:
        html_text = _ensure_full_html_document(html_text, explicit_title or fallback_title)
        title = explicit_title or _derive_html_title(html_text, fallback_title or "AI 输出")
    else:
        title = explicit_title or _derive_markdown_title(text, fallback_title) or fallback_title or "AI 输出"
        html_text = _fallback_html(text, title)
    page, error = await create_html_page(
        title,
        html_text,
        description=str(spec.get("description") or "").strip() or _html_plain(html_text, 160),
        base_id=base_id,
        folder_id=folder_id,
        parent_doc_id=parent_doc_id,
        source="ai",
        session_id=session_id,
    )
    if not page:
        return {"mode": "html", "ok": False, "error": error or "保存 HTML 页面失败"}
    return {
        "mode": "html",
        "ok": True,
        "html_page_id": page["id"],
        "doc_id": page["doc_id"],
        "base_id": page["base_id"],
        "title": page["title"],
        "view_url": page["view_url"],
    }


def _open_local_path(target: Path, select: bool = False) -> tuple[bool, str]:
    """在系统文件管理器中打开目录，或定位到具体 HTML 文件。"""
    target = Path(target)
    if select and not target.exists():
        select = False
    try:
        if os.name == "nt":
            if select:
                subprocess.Popen(f'explorer /select,"{target}"')
            else:
                folder = target if target.is_dir() else target.parent
                os.startfile(str(folder))
        elif sys.platform == "darwin":
            args = ["open", "-R", str(target)] if select else ["open", str(target if target.is_dir() else target.parent)]
            subprocess.Popen(args)
        else:
            folder = target if target.is_dir() else target.parent
            subprocess.Popen(["xdg-open", str(folder)])
        return True, ""
    except Exception as exc:
        return False, str(exc)


class HtmlPageCreateBody(BaseModel):
    title: str = ""
    html: str = ""
    description: str = ""
    base_id: str = ""
    folder_id: str = ""
    parent_doc_id: str = ""


@router.get("/knowledge/html-pages")
async def list_html_pages(
    page: int = 1,
    page_size: int = 12,
    q: str = "",
    base_id: str = "",
):
    harness = await get_harness()
    await _ensure(harness.storage)
    page = max(1, int(page or 1))
    page_size = max(1, min(int(page_size or 12), 100))
    clauses: list[str] = ["1=1"]
    params: list[Any] = []
    query = (q or "").strip()
    if query:
        like = f"%{query}%"
        clauses.append("(p.title LIKE ? OR p.description LIKE ?)")
        params.extend([like, like])
    if (base_id or "").strip():
        clauses.append("p.base_id=?")
        params.append(base_id.strip())
    where = " WHERE " + " AND ".join(clauses)
    async with harness.storage.connect() as db:
        async with db.execute(f"SELECT count(*) AS n FROM kb_html_pages p{where}", params) as cursor:
            total = int((await cursor.fetchone())[0])
        pages = max(1, (total + page_size - 1) // page_size)
        if page > pages:
            page = pages
        offset = (page - 1) * page_size
        async with db.execute(
            "SELECT p.*, b.name AS base_name FROM kb_html_pages p"
            " LEFT JOIN kb_bases b ON b.id=p.base_id"
            f"{where} ORDER BY p.created_at DESC LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ) as cursor:
            rows = [dict(row) for row in await cursor.fetchall()]
    items = [_html_page_out(row, row.get("base_name") or "") for row in rows]
    return ok(
        {
            "items": items,
            "pages": items,
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": pages,
        }
    )


@router.post("/knowledge/html-pages/open-directory")
async def open_html_pages_directory():
    folder = _html_pages_dir()
    ok_open, error = _open_local_path(folder)
    if not ok_open:
        return fail(f"无法打开源文件目录: {error}", 500)
    return ok({"path": str(folder)}, "已打开 HTML 源文件目录")


@router.post("/knowledge/html-pages/{page_id}/open-location")
async def open_html_page_location(page_id: str):
    row = await _html_page_row(page_id)
    if not row:
        return fail("HTML 页面不存在", 404)
    path = _html_page_path(page_id)
    if not path.is_file():
        return fail("HTML 源文件不存在", 404)
    ok_open, error = _open_local_path(path, select=True)
    if not ok_open:
        return fail(f"无法打开源文件位置: {error}", 500)
    return ok({"path": str(path)}, "已打开 HTML 源文件位置")


@router.post("/knowledge/html-pages")
async def create_html_page_endpoint(body: HtmlPageCreateBody):
    title = (body.title or "").strip() or _derive_html_title(body.html, "")
    page, error = await create_html_page(
        title,
        body.html or "",
        description=body.description,
        base_id=body.base_id,
        folder_id=body.folder_id,
        parent_doc_id=body.parent_doc_id,
        source="manual",
    )
    if not page:
        return fail(error or "保存 HTML 页面失败", 400)
    return ok(page, "HTML 页面已保存")


async def _html_page_row(page_id: str) -> dict[str, Any] | None:
    harness = await get_harness()
    await _ensure(harness.storage)
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT p.*, b.name AS base_name FROM kb_html_pages p"
            " LEFT JOIN kb_bases b ON b.id=p.base_id WHERE p.id=?",
            (page_id,),
        ) as cursor:
            row = await cursor.fetchone()
    return dict(row) if row else None


@router.get("/knowledge/html-pages/{page_id}")
async def get_html_page(page_id: str):
    row = await _html_page_row(page_id)
    if not row:
        return fail("HTML 页面不存在", 404)
    return ok(_html_page_out(row, row.get("base_name") or ""))


@router.get("/knowledge/html-pages/{page_id}/raw")
@router.get("/knowledge/html-pages/{page_id}/view")
async def view_html_page(page_id: str):
    row = await _html_page_row(page_id)
    if not row:
        return Response("HTML 页面不存在", status_code=404, media_type="text/plain; charset=utf-8")
    path = _html_page_path(page_id)
    if not path.is_file():
        return Response("HTML 文件不存在", status_code=404, media_type="text/plain; charset=utf-8")
    code = path.read_text(encoding="utf-8", errors="replace")
    return Response(
        content=code,
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/knowledge/html-pages/{page_id}/source")
async def source_html_page(page_id: str):
    row = await _html_page_row(page_id)
    if not row:
        return Response("HTML 页面不存在", status_code=404, media_type="text/plain; charset=utf-8")
    path = _html_page_path(page_id)
    if not path.is_file():
        return Response("HTML 文件不存在", status_code=404, media_type="text/plain; charset=utf-8")
    code = path.read_text(encoding="utf-8", errors="replace")
    return Response(content=code, media_type="text/plain; charset=utf-8")


@router.delete("/knowledge/html-pages/{page_id}")
async def delete_html_page(page_id: str):
    row = await _html_page_row(page_id)
    if not row:
        return fail("HTML 页面不存在", 404)
    harness = await get_harness()
    async with harness.storage.connect() as db:
        if row.get("doc_id"):
            await db.execute("DELETE FROM kb_docs WHERE id=?", (row["doc_id"],))
        await db.execute("DELETE FROM kb_html_pages WHERE id=?", (page_id,))
        await db.commit()
    try:
        _html_page_path(page_id).unlink(missing_ok=True)
    except OSError:
        pass
    return ok({"id": page_id}, "HTML 页面已删除")


async def load_html_pages_for_context(page_ids: list[str] | None, budget: int = 16_000) -> list[dict[str, Any]]:
    ids = [str(item).strip() for item in (page_ids or []) if str(item).strip()]
    if not ids:
        return []
    harness = await get_harness()
    await _ensure(harness.storage)
    placeholders = ",".join("?" for _ in ids)
    async with harness.storage.connect() as db:
        async with db.execute(
            "SELECT p.*, b.name AS base_name FROM kb_html_pages p"
            " LEFT JOIN kb_bases b ON b.id=p.base_id"
            f" WHERE p.id IN ({placeholders})",
            ids,
        ) as cursor:
            rows = [dict(row) for row in await cursor.fetchall()]
    by_id = {row["id"]: row for row in rows}
    ordered = [by_id[item] for item in ids if item in by_id]
    if not ordered:
        return []
    share = min(8_000, max(1_500, int((budget or 16_000) / len(ordered))))
    out: list[dict[str, Any]] = []
    for row in ordered:
        code = ""
        path = _html_page_path(row["id"])
        try:
            if path.is_file():
                code = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            code = ""
        truncated = len(code) > share
        if truncated:
            code = code[:share].rstrip() + "\n<!-- 页面代码过长，已截断 -->"
        out.append(
            {
                "id": row["id"],
                "title": row.get("title") or "HTML 页面",
                "base_name": row.get("base_name") or "",
                "description": row.get("description") or "",
                "html": code,
                "truncated": truncated,
            }
        )
    return out


def format_html_pages_context(pages: list[dict[str, Any]]) -> str:
    if not pages:
        return ""
    lines = [
        "# 用户显式 @ 引用的 HTML 页面",
        "以下是用户引用的独立 HTML 页面（源数据为 HTML 代码），需要参考或修改它们时请直接使用其结构与内容。",
    ]
    for index, page in enumerate(pages, 1):
        meta = " / ".join(part for part in [page.get("base_name") or "", page.get("description") or ""] if part)
        head = f"[{index}] 《{page.get('title') or 'HTML 页面'}》"
        if meta:
            head += f"（{meta}）"
        lines.append(head + "\n```html\n" + (page.get("html") or "") + "\n```")
    return "\n\n".join(lines)
