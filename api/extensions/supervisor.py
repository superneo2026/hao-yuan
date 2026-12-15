from __future__ import annotations

import json
import re
import uuid
from datetime import datetime
from typing import Any, AsyncGenerator

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from configs.configs import prefix
from configs.models import resolve
from core.contracts import Budget, DispatchPlan, ReviewReport, Suggestion, TeamMember, TeamSpec
from core.harness import harness_instance
from core.storage import now
from extensions import roles
from harness.supervisor import act as supervisor_act
from harness.supervisor import snapshot

router = APIRouter(prefix=prefix, tags=["supervisor"])

PAGE_SIZE = 20
HISTORY_TURNS = 12


def _envelope(data: Any = None, message: str = "") -> dict[str, Any]:
    return {"code": 200, "data": data, "message": message}


class ActBody(BaseModel):
    session_id: str
    action: str


class ChatBody(BaseModel):
    message: str
    chat_id: str = ""
    model: str = ""


@router.get("/supervisor/overview")
async def overview():
    harness = harness_instance()
    return _envelope(await snapshot(harness.storage))


@router.get("/supervisor/console")
async def console(page: int = 1):
    harness = harness_instance()
    snap = await snapshot(harness.storage)
    items = snap["items"]
    total = len(items)
    pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
    page = max(1, min(page, pages))
    start = (page - 1) * PAGE_SIZE
    return _envelope(
        {
            **snap,
            "items": items[start : start + PAGE_SIZE],
            "page": page,
            "pages": pages,
            "total": total,
        }
    )


@router.post("/supervisor/act")
async def act(body: ActBody):
    harness = harness_instance()
    result = await supervisor_act(harness, body.session_id, body.action)
    return {"code": 200 if result.get("ok") else 500, "data": result, "message": result.get("message", "")}


class DispatchBody(BaseModel):
    goal: str
    teams: list[str] = []
    provider: str = ""
    model: str = ""
    tokens: int = 0
    seconds: int = 0


class ApplyBody(BaseModel):
    target: str = "role"
    name: str
    change: dict[str, Any] = {}


DISPLAY_FIELDS = {
    "model",
    "effort",
    "skills",
    "knowledge",
    "tools",
    "memory",
    "temperature",
    "avatar",
    "color",
    "display_name",
    "description",
    "instructions",
    "team_instructions",
    "process",
    "team_skills",
    "team_tools",
    "team_knowledge",
    "success_criteria",
    "duties",
}


def _budget(tokens: int, seconds: int, max_agents: int) -> Budget:
    return Budget(
        tokens=max(0, int(tokens or 0)),
        seconds=max(0, int(seconds or 0)),
        max_agents=max(1, int(max_agents or 1)),
    )


def _single_plan(harness, reason: str, body: DispatchBody) -> DispatchPlan:
    meta = roles._role_meta(harness)
    name = roles._default_name(harness)
    role = meta.get(name) or {"title": name}
    return DispatchPlan(
        mode="single",
        role=name,
        display_name=role.get("title") or name,
        budget=_budget(body.tokens, body.seconds, 1),
        approval="ask",
        rationale=reason or "单 Agent 即可完成",
    )


def _team_plan(team: dict[str, Any], reason: str, body: DispatchBody) -> DispatchPlan:
    info = team.get("team") or {}
    lead = str(info.get("leadRoleId") or "")
    members = [str(item) for item in (info.get("memberRoleIds") or [])]
    duties = info.get("duties") or {}
    roster = [
        TeamMember(role=name, duty=str(duties.get(name) or ""), order=index)
        for index, name in enumerate(members)
    ]
    draft = TeamSpec(
        name=team["name"],
        title=team.get("display_name") or team["name"],
        description=team.get("description") or "",
        lead=lead,
        members=roster,
        process=str(info.get("process") or "auto"),
        instructions=str(info.get("instructions") or ""),
        success_criteria=[str(item) for item in (info.get("successCriteria") or [])],
    )
    return DispatchPlan(
        mode="team",
        team=team["name"],
        display_name=team.get("display_name") or team["name"],
        draft=draft,
        budget=_budget(body.tokens, body.seconds, max(1, len(members))),
        approval="ask",
        rationale=reason or "按专家团名册分工执行",
    )


@router.post("/supervisor/dispatch")
async def dispatch(body: DispatchBody):
    """Propose an execution plan (no side effects): single role, expert team, or ad-hoc."""
    harness = harness_instance()
    goal = (body.goal or "").strip()
    if not goal:
        return {"code": 400, "data": None, "message": "请先输入任务内容"}
    pool = roles._system_teams() + roles._installed("team")
    wanted = {str(name).strip() for name in body.teams if str(name).strip()}
    candidates = [team for team in pool if not wanted or team["name"] in wanted]
    plan: DispatchPlan | None = None
    if candidates:
        try:
            picked = await roles.pick_team(
                roles.PickTeamBody(
                    goal=goal,
                    teams=[team["name"] for team in candidates],
                    provider=body.provider,
                    model=body.model,
                )
            )
        except Exception:  # noqa: BLE001 - fall back to rules below
            picked = None
        data = (picked or {}).get("data") if isinstance(picked, dict) else None
        if isinstance(data, dict) and data.get("mode") == "team":
            team = next((item for item in candidates if item["name"] == data.get("team")), None)
            if team:
                plan = _team_plan(team, str(data.get("reason") or ""), body)
        elif isinstance(data, dict) and data.get("mode") == "single":
            plan = _single_plan(harness, str(data.get("reason") or ""), body)
    if plan is None:
        plan = _single_plan(harness, "AI 调度暂不可用，按默认角色单 Agent 执行", body)
    return {"code": 200, "data": plan.model_dump(), "message": ""}


@router.post("/supervisor/adhoc/save")
async def adhoc_save(body: roles.RoleBody):
    """Persist an ad-hoc team (formed by the supervisor) as a reusable expert team."""
    body.type = "team"
    if not (body.name or "").strip():
        base = re.sub(r"[^a-zA-Z0-9]+", "-", body.display_name or "team").strip("-").lower()[:40] or "team"
        body.name = f"{base}-{uuid.uuid4().hex[:5]}"
    body.lead = (body.lead or "").strip()
    body.members = [str(item) for item in (body.members or []) if str(item).strip()]
    return await roles.create_role(body)


def _duration_seconds(session: dict[str, Any]) -> int:
    def parse(value: Any) -> float:
        try:
            return datetime.strptime(str(value), "%Y-%m-%d %H:%M:%S").timestamp()
        except (ValueError, TypeError):
            return 0.0

    start = parse(session.get("created_at"))
    end = parse(session.get("updated_at"))
    return int(end - start) if start and end >= start else 0


async def _build_review(harness, session: dict[str, Any]) -> ReviewReport:
    sid = session["id"]
    status = str(session.get("status") or "")
    try:
        plan = json.loads(session.get("plan") or "{}")
    except (ValueError, TypeError):
        plan = {}
    steps = plan.get("steps") or []
    plan_total = len(steps)
    plan_done = sum(1 for step in steps if step.get("s") == "done")
    try:
        meta = json.loads(session.get("meta") or "{}")
    except (ValueError, TypeError):
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    agent = str(meta.get("agent") or "")
    try:
        skills = [str(item) for item in json.loads(session.get("skills_used") or "[]")]
    except (ValueError, TypeError):
        skills = []
    tokens = int(session.get("context_tokens") or 0)
    messages = await harness.storage._one(
        "SELECT COUNT(*) AS n FROM messages WHERE session_id=?", (sid,)
    ) or {}
    approvals = await harness.storage._fetch(
        "SELECT status, COUNT(*) AS n FROM approvals WHERE session_id=? GROUP BY status", (sid,)
    )
    approval_map = {str(row.get("status")): int(row.get("n") or 0) for row in (approvals or [])}
    issues: list[str] = []
    if status == "error":
        issues.append("任务失败：" + str(session.get("error") or "未知错误")[:120])
    if plan_total and plan_done < plan_total:
        issues.append(f"计划未完成：{plan_done}/{plan_total}")
    if not skills:
        issues.append("未使用任何技能，可能在重复造轮子")
    if tokens >= 80000:
        issues.append("上下文消耗偏高")
    if approval_map.get("pending"):
        issues.append(f"仍有 {approval_map['pending']} 个待审批")
    suggestions: list[Suggestion] = []
    editable = bool(agent) and bool(roles._read_manifest(roles._type_dir("role") / agent))
    if editable:
        if tokens >= 80000:
            suggestions.append(
                Suggestion(
                    target="role",
                    name=agent,
                    change={"effort": "low"},
                    reason="降低推理强度，控制上下文与成本",
                )
            )
        if status == "error":
            suggestions.append(
                Suggestion(
                    target="role",
                    name=agent,
                    change={"memory": True},
                    reason="开启角色记忆，减少重复背景与同类失败",
                )
            )
    metrics = {
        "status": status,
        "agent": agent,
        "plan_done": plan_done,
        "plan_total": plan_total,
        "tokens": tokens,
        "messages": int(messages.get("n") or 0),
        "skills_used": skills,
        "approvals": approval_map,
        "duration_sec": _duration_seconds(session),
        "workspace": session.get("workspace") or "",
    }
    return ReviewReport(
        session_id=sid,
        title=session.get("title") or "",
        outcome=status,
        metrics=metrics,
        issues=issues,
        suggestions=suggestions,
    )


@router.post("/supervisor/review/{session_id}")
async def review(session_id: str):
    harness = harness_instance()
    session = await harness.storage.get_session(session_id)
    if not session:
        return {"code": 404, "data": None, "message": "会话不存在"}
    report = await _build_review(harness, session)
    return {"code": 200, "data": report.model_dump(), "message": ""}


@router.post("/supervisor/apply-suggestion")
async def apply_suggestion(body: ApplyBody):
    if body.target not in ("role", "team") or not body.name:
        return {"code": 400, "data": None, "message": "参数不合法"}
    change = {
        key: value
        for key, value in (body.change or {}).items()
        if key in DISPLAY_FIELDS
    }
    if not change:
        return {"code": 400, "data": None, "message": "没有可应用的修改"}
    if body.target == "team" and "instructions" in change and "team_instructions" not in change:
        change["team_instructions"] = change.pop("instructions")
    try:
        role_body = roles.RoleBody(type=body.target, **change)
    except Exception as exc:  # noqa: BLE001 - invalid suggestion payload
        return {"code": 400, "data": None, "message": f"修改不合法：{exc}"}
    return await roles.update_role(body.target, body.name, role_body)


async def _list_chats(harness):
    return await harness.storage._fetch(
        "SELECT c.id, c.title, c.model, c.created_at, c.updated_at,"
        " (SELECT COUNT(*) FROM supervisor_messages m WHERE m.chat_id=c.id) AS message_count,"
        " (SELECT content FROM supervisor_messages m WHERE m.chat_id=c.id ORDER BY m.created_at DESC LIMIT 1) AS last_message"
        " FROM supervisor_chats c ORDER BY c.updated_at DESC"
    )


@router.get("/supervisor/chats")
async def list_chats():
    harness = harness_instance()
    return _envelope(await _list_chats(harness))


@router.post("/supervisor/chats")
async def create_chat():
    harness = harness_instance()
    cid = uuid.uuid4().hex
    ts = now()
    await harness.storage._write(
        "INSERT INTO supervisor_chats(id, title, model, created_at, updated_at) VALUES (?,?,?,?,?)",
        (cid, "New conversation", "", ts, ts),
    )
    return _envelope({"id": cid, "title": "New conversation", "created_at": ts, "updated_at": ts})


def _decode_actions(value: Any) -> list:
    if isinstance(value, list):
        return value
    try:
        parsed = json.loads(value or "[]")
        return parsed if isinstance(parsed, list) else []
    except (ValueError, TypeError):
        return []


@router.get("/supervisor/chats/{chat_id}/messages")
async def chat_messages(chat_id: str):
    harness = harness_instance()
    rows = await harness.storage._fetch(
        "SELECT * FROM supervisor_messages WHERE chat_id=? ORDER BY created_at ASC, rowid ASC", (chat_id,)
    )
    for row in rows:
        row["actions"] = _decode_actions(row.get("actions"))
        try:
            row["usage"] = json.loads(row.get("usage") or "{}")
        except (ValueError, TypeError):
            row["usage"] = {}
    return _envelope(rows)


@router.delete("/supervisor/chats/{chat_id}/messages")
async def clear_chat_messages(chat_id: str):
    harness = harness_instance()
    await harness.storage._write("DELETE FROM supervisor_messages WHERE chat_id=?", (chat_id,))
    await harness.storage._write(
        "UPDATE supervisor_chats SET title=?, updated_at=? WHERE id=?",
        ("New conversation", now(), chat_id),
    )
    return _envelope({"cleared": chat_id})


@router.delete("/supervisor/chats/{chat_id}")
async def delete_chat(chat_id: str):
    harness = harness_instance()
    await harness.storage._write("DELETE FROM supervisor_messages WHERE chat_id=?", (chat_id,))
    await harness.storage._write("DELETE FROM supervisor_chats WHERE id=?", (chat_id,))
    return _envelope({"deleted": chat_id})


def _system_prompt(snap: dict[str, Any]) -> str:
    lines = []
    for item in snap.get("items", []):
        lines.append(
            f"- [{item['id']}] {item['kind']} | {item['title'][:40]} | status={item['status']} "
            f"health={item['health']} plan={item['plan_done']}/{item['plan_total']} "
            f"tokens={item['context_tokens']}" + (f" ({item['reason']})" if item.get("reason") else "")
        )
    return (
        "You are HaoYuan Supervisor, the operations lead for all AI coding sessions. "
        "You can inspect and manage every session. "
        "Answer questions about task health, progress, blockers and next actions. Be concise and concrete. "
        "You may use Markdown (short lists, bold, code) to make the answer easy to scan.\n"
        "You may append action tokens on their own line to actually perform management:\n"
        "- [[ACTION:approve:<session_id>]] approve all pending tool approvals of a waiting_input session (放行审批).\n"
        "- [[ACTION:approve:all]] approve every waiting_input session at once.\n"
        "- [[ACTION:reject:<session_id>]] reject pending approvals of a waiting_input session.\n"
        "- [[ACTION:resume:<session_id>]] resume an interrupted session with status=error.\n"
        "- [[ACTION:cancel:<session_id>]] stop a running/queued session.\n"
        "Use the full session id exactly as listed. Never guess, shorten or invent ids.\n\n"
        f"Summary: {json.dumps(snap.get('summary', {}), ensure_ascii=False)}\n"
        "Sessions:\n" + ("\n".join(lines) or "(none)")
    )


async def _ensure_chat(harness, chat_id: str, title: str, model_name: str) -> str:
    cid = chat_id.strip() or uuid.uuid4().hex
    ts = now()
    exists = await harness.storage._one("SELECT id FROM supervisor_chats WHERE id=?", (cid,))
    if not exists:
        await harness.storage._write(
            "INSERT INTO supervisor_chats(id, title, model, created_at, updated_at) VALUES (?,?,?,?,?)",
            (cid, (title or "New conversation")[:40], model_name, ts, ts),
        )
    else:
        await harness.storage._write(
            "UPDATE supervisor_chats SET updated_at=?, model=? WHERE id=?", (ts, model_name, cid)
        )
    return cid


async def _history(harness, chat_id: str) -> list[dict[str, Any]]:
    rows = await harness.storage._fetch(
        "SELECT role, content FROM supervisor_messages WHERE chat_id=? ORDER BY created_at DESC, rowid DESC LIMIT ?",
        (chat_id, HISTORY_TURNS),
    )
    return [row for row in reversed(rows) if row.get("role") in ("user", "assistant")]


async def _stream_reply(
    harness, chat_id: str, message: str, model: str
) -> AsyncGenerator[dict[str, Any], None]:
    provider, model_name = resolve("", model)
    chat_id = await _ensure_chat(harness, chat_id, message, model_name)
    history = await _history(harness, chat_id)
    snap = await snapshot(harness.storage)

    messages: list[dict[str, Any]] = [{"role": "system", "content": _system_prompt(snap)}]
    messages.extend({"role": row["role"], "content": row.get("content") or ""} for row in history)
    messages.append({"role": "user", "content": message})

    user_ts = now()
    await harness.storage._write(
        "INSERT INTO supervisor_messages(id, chat_id, role, content, actions, model, provider, usage, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (uuid.uuid4().hex, chat_id, "user", message, "[]", model_name, provider, "{}", user_ts),
    )
    yield {
        "type": "meta",
        "chat_id": chat_id,
        "provider": provider,
        "model": model_name,
        "created_at": user_ts,
    }

    parts: list[str] = []
    usage: dict[str, Any] = {}
    finish_reason = "stop"
    try:
        async for event in harness.gateway.stream(provider, model_name, messages, tools=None, thinking="off"):
            etype = event.get("type")
            if etype == "delta":
                text = event.get("text") or ""
                if text:
                    parts.append(text)
                    yield {"type": "delta", "text": text}
            elif etype == "reasoning":
                text = event.get("text") or ""
                if text:
                    yield {"type": "reasoning", "text": text}
            elif etype == "message":
                usage = event.get("usage") or {}
                provider = event.get("provider") or provider
                model_name = event.get("model") or model_name
                finish_reason = event.get("finish_reason") or finish_reason
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
        await harness.storage._write(
            "INSERT INTO supervisor_messages(id, chat_id, role, content, actions, model, provider, usage, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (uuid.uuid4().hex, chat_id, "assistant", f"⚠️ {error}", "[]", model_name, provider, "{}", now()),
        )
        yield {"type": "error", "chat_id": chat_id, "message": error, "model": model_name, "provider": provider}
        return

    full = "".join(parts)
    actions = []
    for action, sid in re.findall(r"\[\[ACTION:(\w+):([\w*.-]+)\]\]", full):
        result = await supervisor_act(harness, sid, action)
        actions.append({"action": action, "session_id": sid, **result})
    clean = re.sub(r"\s*\[\[ACTION:.*?\]\]", "", full).strip()

    await harness.storage._write(
        "INSERT INTO supervisor_messages(id, chat_id, role, content, actions, model, provider, usage, created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (
            uuid.uuid4().hex,
            chat_id,
            "assistant",
            clean,
            json.dumps(actions, ensure_ascii=False),
            model_name,
            provider,
            json.dumps(usage, ensure_ascii=False),
            now(),
        ),
    )
    await harness.storage._write(
        "UPDATE supervisor_chats SET updated_at=?, title=?, model=? WHERE id=?",
        (now(), message[:40], model_name, chat_id),
    )
    yield {
        "type": "done",
        "reply": clean,
        "chat_id": chat_id,
        "actions": actions,
        "model": model_name,
        "provider": provider,
        "usage": usage,
        "finish_reason": finish_reason,
        "summary": snap.get("summary", {}),
    }


@router.post("/supervisor/chat")
async def chat(body: ChatBody):
    harness = harness_instance()
    if not body.message.strip():
        return {"code": 500, "data": None, "message": "message is empty"}
    result: dict[str, Any] = {}
    async for event in _stream_reply(harness, body.chat_id, body.message.strip(), body.model):
        if event.get("type") == "done":
            result = event
        elif event.get("type") == "error":
            return {"code": 500, "data": event, "message": event.get("message") or "chat failed"}
    if not result:
        return {"code": 500, "data": None, "message": "model returned no reply"}
    return _envelope(result)


@router.post("/supervisor/chat/stream")
async def chat_stream(body: ChatBody):
    harness = harness_instance()
    if not body.message.strip():
        return {"code": 500, "message": "message is empty"}

    async def generator():
        async for event in _stream_reply(harness, body.chat_id, body.message.strip(), body.model):
            yield f"event: {event.get('type', 'message')}\ndata: " + json.dumps(event, ensure_ascii=False) + "\n\n"

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
