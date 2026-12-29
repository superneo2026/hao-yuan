from __future__ import annotations

import asyncio
import json
import os
import re
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from configs.configs import prefix
from configs.models import list_models, resolve
from core import images as chat_images
from core.harness import get_harness
from core.instructions import classify_instruction
from core.storage import now
from extensions.common import fail, ok

router = APIRouter(prefix=prefix, tags=["sessions"])

THINKING_LEVELS = ("", "auto", "off", "low", "high")

DEFAULT_SESSION_TITLES = {
    "",
    "New task",
    "New coding task",
    "New plan",
    "Robot task",
    "New conversation",
    "Untitled",
    "新建任务",
    "新任务",
    "新对话",
    "新会话",
    "新建会话",
    "未命名会话",
    "新方案",
    "机器人任务",
}
TITLE_LANGUAGES = {
    "zh-CN": "Simplified Chinese",
    "zh-TW": "Traditional Chinese",
    "en": "English",
    "ja": "Japanese",
    "de": "German",
    "ko": "Korean",
    "fr": "French",
    "es": "Spanish",
    "pt-BR": "Brazilian Portuguese",
    "it": "Italian",
    "pl": "Polish",
}
_title_tasks: set[asyncio.Task] = set()


def _is_default_title(title: str) -> bool:
    return (title or "").strip() in DEFAULT_SESSION_TITLES


def _fallback_title(content: str, locale: str = "") -> str:
    text = re.sub(r"```[\s\S]*?```", " ", content or "")
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"^(?:你好|您好|嗨|哈喽|hi|hello|hey)[，,。.!！?？\s]*", "", text, flags=re.I)
    text = re.sub(r"^(?:请|麻烦|帮我|帮忙|给我|please|can you|could you|help me)\s*", "", text, flags=re.I)
    text = text.strip(" \t\r\n\"'`“”‘’#*-")
    if not text:
        return ""
    limit = 24 if re.search(r"[\u4e00-\u9fff]", text) else 56
    if len(text) > limit:
        text = text[:limit].rstrip() + "…"
    return text


def _clean_title(title: str) -> str:
    value = re.sub(r"\s+", " ", title or "").strip()
    value = value.strip(" \t\r\n\"'`“”‘’#*-")
    value = re.sub(r"^(?:标题|title)\s*[：:]\s*", "", value, flags=re.I)
    value = re.sub(r"[。.!！?？]+$", "", value).strip()
    return value[:80]


async def _generate_session_title(harness, session: dict[str, Any], content: str, locale: str) -> None:
    language = TITLE_LANGUAGES.get(locale)
    if not language:
        return
    # Skip the whole model round-trip when the session already has a real title
    # (for example one supplied by the caller). Previously this check ran only
    # after generating a title, so every titled session still paid for an extra
    # LLM completion whose result was then discarded.
    try:
        current = await harness.storage.get_session(session["id"])
    except Exception:
        return
    if not current or not _is_default_title(current.get("title")):
        return
    provider = session.get("provider") or resolve(None, None)[0]
    model = session.get("model") or ""
    title = ""
    if provider != "mock":
        messages = [
            {
                "role": "system",
                "content": (
                    f"Write a very short conversation title in {language} "
                    "(at most 8 words or 24 Chinese characters). "
                    "Reply with the title only, without quotes, numbering, or trailing punctuation."
                ),
            },
            {"role": "user", "content": (content or "")[:2000]},
        ]
        try:
            title = _clean_title(await harness.gateway.complete_text(provider, model, messages, thinking="off"))
        except Exception:
            title = ""
    if not title:
        title = _fallback_title(content)
    if not title:
        return
    try:
        await harness.storage.update_session(session["id"], title=title)
        await harness.events.emit(session["id"], "session.updated", {"title": title})
    except Exception:
        return


def _spawn_title_task(harness, session: dict[str, Any], content: str, locale: str) -> None:
    task = asyncio.create_task(_generate_session_title(harness, session, content, locale))
    _title_tasks.add(task)
    task.add_done_callback(_title_tasks.discard)


class SessionCreate(BaseModel):
    kind: str = "auto"
    title: str = ""
    provider: str = ""
    model: str = ""
    workspace: str = ""
    template_id: str = ""
    thinking: str = ""
    gate_mode: str = ""
    gate_allow: list[str] = []
    skills: list[str] = []
    meta: dict[str, Any] = {}


class MentionAgent(BaseModel):
    name: str
    label: str = ""


class MentionDoc(BaseModel):
    id: str
    title: str = ""
    base_name: str = ""


class MentionRef(BaseModel):
    name: str
    label: str = ""


class MentionHtml(BaseModel):
    id: str
    title: str = ""
    base_name: str = ""


class MentionTeam(BaseModel):
    name: str
    label: str = ""
    members: list[str] = []


class MessageImage(BaseModel):
    id: str = ""
    name: str = ""
    mime: str = ""
    size: int = 0


class MessageSend(BaseModel):
    content: str = ""
    locale: str = ""
    agents: list[MentionAgent] = []
    docs: list[MentionDoc] = []
    html_pages: list[MentionHtml] = []
    skills: list[MentionRef] = []
    connectors: list[MentionRef] = []
    teams: list[MentionTeam] = []
    agent: str = ""
    output: dict[str, Any] = {}
    images: list[MessageImage] = []


class TitleBody(BaseModel):
    title: str


class ModelBody(BaseModel):
    provider: str = ""
    model: str = ""


class ThinkingBody(BaseModel):
    thinking: str = ""


class WorkspaceBody(BaseModel):
    workspace: str = ""


class GateBody(BaseModel):
    mode: str = ""
    allow: list[str] = []


class ConfirmBody(BaseModel):
    call_id: str
    ok: bool = True


def _pending(harness, session_id: str):
    return harness.manager.get_pending(session_id)


async def _propagate_gate_to_workers(harness, origin_session_id: str, gate_mode: str, gate_allow: str) -> None:
    """Apply an origin-session permission change to its running worker sessions.

    Workers are separate sessions; without this a user changing the origin to
    "allow_all" would still see workers stuck on approvals. Pending approvals
    are released immediately when the mode becomes allow_all.
    """
    try:
        rows = await harness.storage._fetch(
            "SELECT DISTINCT t.session_id FROM orchestration_tasks t "
            "JOIN orchestrations o ON t.orch_id=o.id "
            "WHERE o.origin_session_id=? AND o.status IN ('planning','running','merging') "
            "AND t.session_id IS NOT NULL AND t.session_id != ''",
            (origin_session_id,),
        )
    except Exception:
        return
    for row in rows or []:
        worker_id = str(row.get("session_id") or "")
        if not worker_id:
            continue
        try:
            await harness.storage.update_session(worker_id, gate_mode=gate_mode, gate_allow=gate_allow)
            await harness.events.emit(
                worker_id, "session.updated", {"gate_mode": gate_mode, "gate_allow": gate_allow}
            )
            if gate_mode == "allow_all":
                pending = harness.manager.get_pending(worker_id)
                if pending and pending.get("approval_id"):
                    await harness.manager.resolve_approval(
                        pending["approval_id"], True, "orchestration gate set to allow_all", "system"
                    )
        except Exception:
            continue


RUN_TERMINAL_STATUSES = {"done", "error", "cancelled", "completed", "failed", "idle"}
SESSION_TERMINAL_STATUSES = {"done", "error", "cancelled", "idle"}


def _parse_ts(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(str(value), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def _elapsed_seconds(start: str, end: str) -> float:
    began = _parse_ts(start)
    if not began:
        return 0.0
    finished = _parse_ts(end) or datetime.now()
    return round(max(0.0, (finished - began).total_seconds()), 1)


CLIP_MARK = "\n…[truncated for display; full content is stored server-side]"


def _clip(value: Any, limit: int) -> tuple[str, bool]:
    text = value if isinstance(value, str) else ("" if value is None else str(value))
    if limit <= 0 or len(text) <= limit:
        return text, False
    head = int(limit * 0.75)
    tail = max(0, limit - head)
    return text[:head] + CLIP_MARK + (text[-tail:] if tail else ""), True


def _compact_message(row: dict[str, Any]) -> None:
    """Trim heavy fields for list rendering.

    Reasoning, tool output and tool args dominate payload size on long sessions
    (hundreds of KB) but the UI only surfaces summaries. The full values stay in
    the database; this only affects the paged conversation view.
    """
    clipped = False
    if row.get("role") == "tool":
        # Tool-call args already live on the assistant row; the tool row copy is
        # redundant for display.
        content_limit = 1800
        if row.get("tool_args"):
            row["tool_args"] = ""
            clipped = True
    else:
        content_limit = 8000
        row["tool_args"], hit = _clip(row.get("tool_args"), 1500)
        clipped = clipped or hit
    row["content"], hit = _clip(row.get("content"), content_limit)
    clipped = clipped or hit
    row["reasoning"], hit = _clip(row.get("reasoning"), 1200)
    clipped = clipped or hit
    if clipped:
        row["truncated"] = True


def _message_usage(row: dict[str, Any]) -> dict[str, Any]:
    prompt = int(row.get("prompt_tokens") or 0)
    completion = int(row.get("completion_tokens") or 0)
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
        "cached_tokens": int(row.get("cached_tokens") or 0),
        "reasoning_tokens": int(row.get("reasoning_tokens") or 0),
    }


@router.get("/models")
async def models():
    return ok({"providers": list_models()})


@router.get("/agents")
async def agents():
    harness = await get_harness()
    return ok(harness.agents.list())


@router.get("/tools")
async def tools():
    harness = await get_harness()
    return ok([spec.model_dump() for spec in harness.tools.list_specs()])


def _same_workspace(left: str, right: str) -> bool:
    if not left or not right:
        return False
    return os.path.normcase(os.path.abspath(left)) == os.path.normcase(os.path.abspath(right))


def _ensure_workspace(path: str, *, allow_create: bool = False) -> tuple[str, bool]:
    """会话引用的工作区被外部删除时按需就地重建，避免整个会话直接不可用。

    只允许为会话原本绑定的同路径工作区重建，绝不根据请求参数新建任意目录。
    返回 (正常化后的路径, 是否重建过)。空路径与根目录不处理。
    """
    raw = (path or "").strip()
    if not raw or raw == "/":
        return raw, False
    if os.path.isdir(raw):
        return raw, False
    if not allow_create:
        return raw, False
    try:
        os.makedirs(raw, exist_ok=True)
    except OSError:
        return raw, False
    return raw, os.path.isdir(raw)


@router.post("/sessions")
async def create_session(body: SessionCreate):
    harness = await get_harness()
    if body.kind not in ("auto", "dev", "coding", "plan", "robot", "general"):
        return fail("kind must be auto/dev/plan/robot/general")
    if body.thinking not in THINKING_LEVELS:
        return fail("thinking must be empty/auto/off/low/high")
    workspace = (body.workspace or "").strip()
    if workspace and not os.path.isdir(workspace):
        return fail(f"workspace does not exist: {workspace}")
    provider, model = resolve(body.provider, body.model)
    meta = dict(body.meta or {})
    meta.setdefault("requested_provider", (body.provider or "").strip())
    meta.setdefault("requested_model", (body.model or "").strip())
    title = body.title or {
        "auto": "New task",
        "dev": "New coding task",
        "coding": "New coding task",
        "plan": "New plan",
        "robot": "Robot task",
        "general": "New conversation",
    }.get(body.kind, "New task")
    session = await harness.manager.create_session(
        kind=body.kind,
        title=title,
        provider=provider,
        model=model,
        workspace=workspace,
        template_id=body.template_id,
        thinking=body.thinking,
        gate_mode=body.gate_mode if body.gate_mode in ("", "ask", "allow_list", "allow_all") else "",
        gate_allow=body.gate_allow,
        skills=body.skills,
        meta=meta,
    )
    await harness.events.emit(session["id"], "session.created", {"session": session})
    return ok(session)


def _attach_delivery(session: dict[str, Any]) -> None:
    raw = session.get("delivery_json")
    delivery: Any = None
    if isinstance(raw, str) and raw.strip():
        try:
            delivery = json.loads(raw)
        except (ValueError, TypeError):
            delivery = None
    elif isinstance(raw, dict):
        delivery = raw
    session["delivery"] = delivery if isinstance(delivery, dict) and delivery else None


@router.get("/sessions")
async def list_sessions(include_hidden: bool = True):
    harness = await get_harness()
    sessions = await harness.manager.list_sessions(include_hidden=include_hidden)
    totals = await harness.storage.usage_totals_by_sessions([session["id"] for session in sessions])
    for session in sessions:
        usage = totals.get(session["id"]) or {}
        session["cached_tokens"] = usage.get("cached_tokens", 0)
        session["reasoning_tokens"] = usage.get("reasoning_tokens", 0)
        session["pending"] = _pending(harness, session["id"])
        _attach_delivery(session)
    return ok(sessions)


@router.get("/sessions/{session_id}")
async def get_session(session_id: str):
    harness = await get_harness()
    session = await harness.manager.get_session(session_id)
    if not session:
        return fail("session not found", 404)
    first = await harness.storage.first_user_message(session_id)
    session["first_question"] = (first or {}).get("content", "")[:200] if first else ""
    usage_totals = await harness.storage.session_usage_totals(session_id)
    session["cached_tokens"] = usage_totals["cached_tokens"]
    session["reasoning_tokens"] = usage_totals["reasoning_tokens"]
    session["pending"] = _pending(harness, session_id)
    last_event = await harness.storage.last_event(session_id)
    session["last_event_id"] = int(last_event["id"]) if last_event else 0
    runs = await harness.storage._fetch(
        "SELECT id, status, provider, model, output, error, step_count, created_at, updated_at"
        " FROM runs WHERE session_id=? ORDER BY created_at DESC LIMIT 20",
        (session_id,),
    )
    for run in runs:
        # Single canonical lowercase status; callers should not have to normalise.
        status = str(run.get("status") or "").lower()
        run["status"] = status
        run["finished"] = status in RUN_TERMINAL_STATUSES
        run["started_at"] = run.get("created_at") or ""
        run["finished_at"] = run.get("updated_at") if run["finished"] else ""
        run["elapsed_s"] = _elapsed_seconds(run.get("created_at") or "", run.get("updated_at") or "")
    session["status"] = str(session.get("status") or "").lower()
    session["active"] = harness.manager.is_active(session_id)
    latest = runs[0] if runs else {}
    session["started_at"] = latest.get("created_at") or session.get("created_at") or ""
    session["finished_at"] = latest.get("finished_at") or ""
    session["elapsed_s"] = (
        latest.get("elapsed_s")
        if latest
        else _elapsed_seconds(session.get("created_at") or "", session.get("updated_at") or "")
    )
    session["finished"] = session["status"] in SESSION_TERMINAL_STATUSES and not session["active"]
    session["checkpoint"] = await harness.storage.latest_checkpoint(session_id)
    _attach_delivery(session)
    return ok({"session": session, "runs": runs})


@router.get("/sessions/{session_id}/delivery")
async def get_session_delivery(session_id: str):
    harness = await get_harness()
    session = await harness.manager.get_session(session_id)
    if not session:
        return fail("session not found", 404)
    _attach_delivery(session)
    return ok({"delivery": session.get("delivery")})


@router.patch("/sessions/{session_id}")
async def patch_session(session_id: str, body: dict[str, Any]):
    harness = await get_harness()
    session = await harness.manager.get_session(session_id)
    if not session:
        return fail("session not found", 404)
    active = harness.manager.is_active(session_id) or session["status"] in ("running", "queued", "waiting_input")
    try:
        session_meta = json.loads(session.get("meta") or "{}")
    except (ValueError, TypeError):
        session_meta = {}
    builder_meta = session_meta.get("builder") if isinstance(session_meta, dict) else None
    fields: dict[str, Any] = {}
    if "title" in body and body["title"]:
        fields["title"] = str(body["title"]).strip()[:200]
    if "workspace" in body:
        if builder_meta:
            return fail("构建会话的工作区已锁定，不能更改")
        if active:
            return fail("stop the session before changing workspace")
        requested = str(body.get("workspace") or "").strip()
        current_workspace = str(session.get("workspace") or "").strip()
        workspace, workspace_recreated = _ensure_workspace(
            requested, allow_create=_same_workspace(requested, current_workspace)
        )
        if workspace and not os.path.isdir(workspace):
            return fail(f"workspace does not exist: {workspace}")
        fields["workspace"] = workspace
        if workspace_recreated:
            fields["meta"] = json.dumps({**session_meta, "workspace_recreated": True}, ensure_ascii=False)
    if "thinking" in body:
        if body["thinking"] not in THINKING_LEVELS:
            return fail("invalid thinking level")
        fields["thinking"] = body["thinking"]
    if "model" in body or "provider" in body:
        if active:
            return fail("stop the session before switching model")
        requested_provider = str(body.get("provider") or session["provider"] or "").strip()
        requested_model = str(body.get("model") or "").strip()
        auto_model = requested_model.lower() == "auto" or requested_provider.lower() == "auto"
        if auto_model:
            provider, model = resolve("auto", "auto")
        else:
            provider, model = resolve(requested_provider, requested_model)
        fields["provider"] = provider
        fields["model"] = model
        # run_session() prefers the originally requested provider/model stored in
        # meta, so update it too; otherwise a switched model is ignored forever.
        try:
            meta = json.loads(session.get("meta") or "{}")
        except (ValueError, TypeError):
            meta = {}
        if not isinstance(meta, dict):
            meta = {}
        meta["requested_provider"] = "auto" if auto_model else provider
        meta["requested_model"] = "auto" if auto_model else model
        fields["meta"] = json.dumps(meta, ensure_ascii=False)
    if "gate_mode" in body:
        if builder_meta:
            return fail("构建会话的权限已锁定，不能更改")
        mode = body["gate_mode"]
        if mode not in ("", "ask", "allow_list", "allow_all"):
            return fail("invalid gate mode")
        fields["gate_mode"] = mode
        fields["gate_allow"] = json.dumps(body.get("gate_allow") or [], ensure_ascii=False) if body.get("gate_allow") else ""
    if "skills" in body:
        fields["skills"] = json.dumps([s for s in body.get("skills") or [] if isinstance(s, str)], ensure_ascii=False)
    if "kind" in body and body["kind"] in ("auto", "dev", "coding", "plan", "robot", "general"):
        fields["kind"] = body["kind"]
    if fields:
        await harness.storage.update_session(session_id, **fields)
        await harness.events.emit(session_id, "session.updated", fields)
        if "gate_mode" in fields:
            await _propagate_gate_to_workers(
                harness,
                session_id,
                str(fields.get("gate_mode") or ""),
                str(fields.get("gate_allow") or ""),
            )
    return ok(await harness.manager.get_session(session_id))


@router.delete("/sessions")
async def purge_all_sessions():
    harness = await get_harness()
    rows = await harness.storage._fetch("SELECT id FROM sessions")
    purged = 0
    for row in rows:
        try:
            await harness.manager.purge(row["id"])
            purged += 1
        except Exception:
            continue
    await harness.storage.vacuum()
    return ok({"purged": purged})


@router.delete("/sessions/{session_id}")
async def hide_session(session_id: str):
    harness = await get_harness()
    if not await harness.manager.get_session(session_id):
        return fail("session not found", 404)
    await harness.manager.archive(session_id)
    return ok({"hidden": session_id})


@router.post("/sessions/{session_id}/unhide")
async def unhide_session(session_id: str):
    harness = await get_harness()
    if not await harness.manager.get_session(session_id):
        return fail("session not found", 404)
    await harness.manager.unhide(session_id)
    return ok(await harness.manager.get_session(session_id))


@router.delete("/sessions/{session_id}/purge")
async def purge_session(session_id: str):
    harness = await get_harness()
    if not await harness.manager.get_session(session_id):
        return fail("session not found", 404)
    await harness.manager.purge(session_id)
    await harness.storage.vacuum()
    return ok({"purged": session_id})


@router.post("/sessions/{session_id}/clear")
async def clear_session(session_id: str):
    harness = await get_harness()
    if not await harness.manager.get_session(session_id):
        return fail("session not found", 404)
    await harness.manager.cancel(session_id)
    harness.manager.clear_pending(session_id)
    await harness.storage.delete_messages(session_id)
    await harness.storage.delete_events(session_id)
    await harness.storage.clear_checkpoints(session_id)
    await harness.storage.update_session(session_id, summary="", summary_upto=0, plan="", status="idle", error="")
    await harness.events.emit(session_id, "session.cleared", {"id": session_id})
    return ok({"cleared": session_id})


@router.get("/sessions/{session_id}/messages")
async def get_messages(session_id: str, limit: int = 0, before: int = 0):
    harness = await get_harness()
    if limit and limit > 0:
        rows = await harness.storage.list_messages_tail(
            session_id, limit=min(limit, 2000), before_rowid=before
        )
    else:
        rows = await harness.storage.list_messages(session_id)
    for row in rows:
        _compact_message(row)
        row["usage"] = _message_usage(row)
    return ok(rows)


def _mention_refs(items: list[MentionRef], seen: set[str]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for item in items:
        name = (item.name or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        out.append({"name": name, "label": (item.label or name).strip()})
    return out


def _mention_meta(body: MessageSend) -> dict[str, Any]:
    """把前端结构化 @ 选择（角色/团队/文档/技能/连接器）整理成随消息持久化的元数据。"""
    agents: list[dict[str, str]] = []
    seen_agents: set[str] = set()
    for item in body.agents or []:
        name = (item.name or "").strip()
        if not name or name in seen_agents:
            continue
        seen_agents.add(name)
        agents.append({"name": name, "label": (item.label or name).strip()})
    docs: list[dict[str, str]] = []
    seen_docs: set[str] = set()
    for item in body.docs or []:
        doc_id = (item.id or "").strip()
        if not doc_id or doc_id in seen_docs:
            continue
        seen_docs.add(doc_id)
        docs.append(
            {
                "id": doc_id,
                "title": (item.title or "").strip(),
                "base_name": (item.base_name or "").strip(),
            }
        )
    html_pages: list[dict[str, str]] = []
    seen_html: set[str] = set()
    for item in body.html_pages or []:
        page_id = (item.id or "").strip()
        if not page_id or page_id in seen_html:
            continue
        seen_html.add(page_id)
        html_pages.append(
            {
                "id": page_id,
                "title": (item.title or "").strip(),
                "base_name": (item.base_name or "").strip(),
            }
        )
    skills = _mention_refs(body.skills or [], set())
    connectors = _mention_refs(body.connectors or [], set())
    teams: list[dict[str, Any]] = []
    seen_teams: set[str] = set()
    for item in body.teams or []:
        name = (item.name or "").strip()
        if not name or name in seen_teams:
            continue
        seen_teams.add(name)
        teams.append(
            {
                "name": name,
                "label": (item.label or name).strip(),
                "members": [str(member).strip() for member in (item.members or []) if str(member).strip()],
            }
        )
    override = (body.agent or "").strip()
    if not override and len(agents) == 1:
        override = agents[0]["name"]
    meta: dict[str, Any] = {}
    if override:
        meta["agent"] = override
    if agents:
        meta["agent_mentions"] = agents
    if teams:
        meta["team_mentions"] = teams
    if docs:
        meta["doc_mentions"] = docs
    if html_pages:
        meta["html_mentions"] = html_pages
    if skills:
        meta["skill_mentions"] = skills
    if connectors:
        meta["connector_mentions"] = connectors
    raw_output = body.output if isinstance(body.output, dict) else {}
    output_mode = str(raw_output.get("mode") or "").strip().lower()
    if output_mode in {"kb", "html"}:
        output = {"mode": output_mode}
        for key in ("base_id", "folder_id", "parent_doc_id", "title", "description"):
            value = str(raw_output.get(key) or "").strip()
            if value:
                output[key] = value[:200] if key == "title" else value[:400]
        meta["output_target"] = output
    return meta


@router.post("/sessions/{session_id}/messages")
async def send_message(session_id: str, body: MessageSend):
    harness = await get_harness()
    content = (body.content or "").strip()
    images, invalid_images = chat_images.normalize_image_refs([item.model_dump() for item in (body.images or [])])
    if invalid_images:
        return fail("图片不存在或已失效，请重新上传", 400)
    if len(images) > chat_images.MAX_IMAGES_PER_MESSAGE:
        return fail(f"单条消息最多上传 {chat_images.MAX_IMAGES_PER_MESSAGE} 张图片", 400)
    if not content and not images:
        return fail("message is empty")
    verdict_text = content or "[图片]"
    session = await harness.manager.get_session(session_id)
    if not session:
        return fail("session not found", 404)
    active = harness.manager.is_active(session_id) or session["status"] in ("running", "queued", "waiting_input")
    verdict = classify_instruction(verdict_text)
    if not active:
        try:
            plan = json.loads(session.get("plan") or "{}")
            steps = plan.get("steps") or []
            if steps and all(step.get("s") in ("done", "failed", "skipped") for step in steps):
                plan["steps"] = []
                await harness.storage.update_session(session_id, plan=json.dumps(plan, ensure_ascii=False))
        except (ValueError, TypeError):
            pass
    mention_meta = _mention_meta(body)
    if images:
        mention_meta["images"] = images
    message = await harness.storage.add_message(session_id, "", "user", content, meta=mention_meta)
    await harness.events.emit(
        session_id,
        "message.saved",
        {
            "msg_id": message["id"],
            "role": "user",
            "content": content,
            "appended": active,
            "kind": verdict.kind,
            "priority": verdict.priority,
            "meta": mention_meta,
        },
    )
    result = {
        "msg_id": message["id"],
        "session_id": session_id,
        "appended": active,
        "kind": verdict.kind,
        "priority": verdict.priority,
        "meta": mention_meta,
    }
    if active and verdict.kind != "chatter":
        await harness.events.emit(
            session_id,
            "instruction.queued",
            {
                "msg_id": message["id"],
                "kind": verdict.kind,
                "priority": verdict.priority,
                "preview": (content or "图片")[:160],
                "interrupted": verdict.kind == "interrupt",
            },
        )
    if body.locale and _is_default_title(session.get("title")):
        first = await harness.storage.first_user_message(session_id)
        if first and first["id"] == message["id"]:
            _spawn_title_task(harness, session, content or ("图片" if images else ""), body.locale)
    if active and verdict.kind == "interrupt":
        empty_plan = {"title": "", "steps": []}
        await harness.storage.update_session(session_id, plan=json.dumps(empty_plan, ensure_ascii=False))
        await harness.events.emit(session_id, "plan.updated", empty_plan)
        result["interrupted"] = await harness.manager.interrupt(session_id)
        if not result["interrupted"] and not harness.manager.is_active(session_id):
            harness.manager.enqueue(session_id)
        return ok(result)
    if not active or not harness.manager.is_active(session_id):
        harness.manager.enqueue(session_id)
    return ok(result)


@router.get("/sessions/{session_id}/events")
async def get_events(
    session_id: str, after_id: int = 0, limit: int = 2000, run_id: str = "", tail: bool = False
):
    harness = await get_harness()
    return ok(
        await harness.events.replay(
            session_id, after_id=after_id, limit=limit, run_id=run_id, tail=tail
        )
    )


@router.get("/sessions/{session_id}/stream")
async def stream_events(session_id: str, request: Request, after_id: int = 0, run_id: str = ""):
    harness = await get_harness()
    header_last = request.headers.get("last-event-id", "").strip()
    if after_id == 0 and header_last.isdigit():
        after_id = int(header_last)

    async def generator():
        cursor = after_id
        idle = 0
        while True:
            events = await harness.events.replay(session_id, after_id=cursor, run_id=run_id)
            for event in events:
                cursor = event["id"]
                idle = 0
                yield (
                    f"id: {event['id']}\n"
                    f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"
                )
            session = await harness.storage.get_session(session_id)
            if events:
                continue
            idle += 1
            if idle % 15 == 0:
                yield ": ping\n\n"
            if session and session["status"] in ("done", "error", "idle") and not harness.manager.is_active(session_id):
                yield f"data: {json.dumps({'type': 'stream.end', 'status': session['status'], 'last_seq': cursor}, ensure_ascii=False)}\n\n"
                break
            await asyncio.sleep(0.2)

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/sessions/{session_id}/cancel")
async def cancel_session(session_id: str):
    harness = await get_harness()
    cancelled = await harness.manager.cancel(session_id)
    if not cancelled:
        session = await harness.manager.get_session(session_id)
        if session and session["status"] in ("running", "queued", "waiting_input"):
            await harness.storage.update_session(session_id, status="error", error="用户取消")
    return ok({"cancelled": cancelled})


@router.post("/sessions/{session_id}/resume")
async def resume_session(session_id: str):
    harness = await get_harness()
    session = await harness.manager.get_session(session_id)
    if not session:
        return fail("session not found", 404)
    if harness.manager.is_active(session_id):
        return ok({"resumed": False, "reason": "already active"})
    if session["status"] not in ("error", "idle"):
        return ok({"resumed": False, "reason": "only error/idle sessions can resume"})
    has_user = await harness.storage.first_user_message(session_id)
    if not has_user:
        return ok({"resumed": False, "reason": "no user message"})
    harness.manager.mark_resume(session_id)
    await harness.storage.update_session(session_id, status="idle", error="", resume_count=0)
    queued = harness.manager.enqueue(session_id)
    return ok({"resumed": queued})


@router.post("/sessions/{session_id}/confirm")
async def confirm(session_id: str, body: ConfirmBody):
    harness = await get_harness()
    resolved = await harness.manager.resolve_by_call(session_id, body.call_id, body.ok)
    return ok({"resolved": resolved})


@router.get("/sessions/{session_id}/artifacts")
async def artifacts(session_id: str):
    harness = await get_harness()
    return ok(await harness.storage.list_artifacts(session_id))


@router.get("/sessions/{session_id}/pending")
async def pending(session_id: str):
    harness = await get_harness()
    return ok(harness.manager.get_pending(session_id))


@router.post("/voice-chat")
async def voice_chat(body: MessageSend):
    harness = await get_harness()
    content = (body.content or "").strip()
    if not content:
        return fail("message is empty")
    provider, model = resolve("", "")
    reply = await harness.gateway.complete_text(
        provider,
        model,
        [
            {"role": "system", "content": "You are a voice assistant. Reply in spoken Chinese, at most 3 short sentences. No markdown."},
            {"role": "user", "content": content},
        ],
        thinking="off",
    )
    return ok({"reply": reply, "model": {"provider": provider, "model": model}})
