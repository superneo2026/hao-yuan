from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from configs.configs import prefix
from core.harness import harness_instance
from extensions.common import fail, ok
from plugins.evolution.service import get_service

router = APIRouter(prefix=prefix, tags=["evolution"])


def _service():
    service = get_service()
    try:
        service.bind(harness_instance())
    except Exception:
        pass
    return service


class MemoryBody(BaseModel):
    text: str = ""
    scope: str = "user"
    workspace: str = ""
    pinned: bool | None = None


class MemoryPatchBody(BaseModel):
    text: str | None = None
    pinned: bool | None = None


class SkillBody(BaseModel):
    name: str = ""
    title: str = ""
    description: str = ""
    kinds: list[str] = ["*"]
    triggers: list[str] = []
    body: str = ""
    task_type: str = ""


class SettingsBody(BaseModel):
    enabled: bool | None = None
    memory_enabled: bool | None = None
    skills_enabled: bool | None = None
    memory_auto: bool | None = None
    skills_auto: bool | None = None
    share_enabled: bool | None = None


class CuratorBody(BaseModel):
    session_id: str = ""


class ImportBody(BaseModel):
    payload: dict[str, Any] | None = None
    data: dict[str, Any] | None = None


@router.get("/evolution/overview")
async def overview():
    return ok(_service().overview())


@router.get("/evolution/memories")
async def list_memories(scope: str = "", owner: str = "", limit: int = 0, offset: int = 0):
    return ok(_service().store.list_memories(scope=scope, owner=owner, limit=limit, offset=offset))


@router.get("/evolution/memories/search")
async def search_memories(q: str = "", scope: str = "", workspace: str = "", limit: int = 10):
    return ok(_service().search_memories(q, scope=scope, workspace=workspace, limit=limit))


@router.post("/evolution/memories")
async def add_memory(body: MemoryBody):
    service = _service()
    if not service._enabled("memory_enabled"):
        return fail("记忆功能已关闭", 403)
    try:
        result = service.add_memory(body.text, scope=body.scope, workspace=body.workspace, source="manual", actor="user")
    except ValueError as exc:
        return fail(str(exc), 400)
    return ok(result, "记忆已保存")


@router.put("/evolution/memories/{mid}")
async def update_memory(mid: str, body: MemoryPatchBody):
    service = _service()
    if not service._enabled("memory_enabled"):
        return fail("记忆功能已关闭", 403)
    try:
        result = service.update_memory(mid, text=body.text, pinned=body.pinned)
    except ValueError as exc:
        return fail(str(exc), 400)
    return ok(result, "记忆已更新")


@router.delete("/evolution/memories/{mid}")
async def delete_memory(mid: str):
    ok_deleted = _service().delete_memory(mid)
    if not ok_deleted:
        return fail("记忆不存在", 404)
    return ok({"deleted": True}, "记忆已删除")


@router.get("/evolution/skills")
async def list_skills():
    return ok(_service().list_skills())


@router.post("/evolution/skills")
async def save_skill(body: SkillBody):
    service = _service()
    if not service._enabled("skills_enabled"):
        return fail("技能自进化已关闭", 403)
    try:
        result = service.save_skill(
            body.name,
            body.title,
            body.description,
            body.kinds,
            body.triggers,
            body.body,
            actor="user",
            reason="evolution center",
            task_type=body.task_type,
        )
    except ValueError as exc:
        return fail(str(exc), 400)
    return ok(result, "技能已保存")


@router.post("/evolution/skills/{name}/archive")
async def archive_skill(name: str):
    try:
        _service().archive_skill(name, actor="user", reason="archived from evolution center")
    except ValueError as exc:
        return fail(str(exc), 400)
    return ok({"archived": True}, "技能已归档")


@router.post("/evolution/skills/{name}/restore")
async def restore_skill(name: str):
    try:
        result = _service().restore_skill(name, actor="user")
    except ValueError as exc:
        return fail(str(exc), 400)
    return ok(result, "技能已恢复")


@router.post("/evolution/skills/{name}/rollback")
async def rollback_skill(name: str):
    try:
        result = _service().rollback_skill(name, actor="user")
    except ValueError as exc:
        return fail(str(exc), 400)
    return ok(result, "技能已回滚")


@router.get("/evolution/proposals")
async def list_proposals(status: str = ""):
    return ok(_service().list_proposals(status=status))


@router.post("/evolution/proposals/{pid}/approve")
async def approve_proposal(pid: str):
    try:
        result = _service().approve_proposal(pid)
    except ValueError as exc:
        return fail(str(exc), 400)
    return ok(result, "提案已采纳")


@router.post("/evolution/proposals/{pid}/reject")
async def reject_proposal(pid: str):
    try:
        result = _service().reject_proposal(pid)
    except ValueError as exc:
        return fail(str(exc), 400)
    return ok(result, "提案已拒绝")


@router.get("/evolution/activity")
async def activity(limit: int = 50, offset: int = 0):
    return ok(_service().store.list_mutations(limit=limit, offset=offset))


@router.get("/evolution/settings")
async def read_settings():
    return ok(_service().settings())


@router.put("/evolution/settings")
async def write_settings(body: SettingsBody):
    values = {key: value for key, value in body.model_dump().items() if value is not None}
    service = _service()
    data = service.update_settings(values)
    service.store.add_mutation("user", "settings.update", "settings", "", "", str(sorted(values)))
    return ok(data, "设置已保存")


@router.post("/evolution/curator/run")
async def curator_run(body: CuratorBody):
    service = _service()
    if not service._enabled():
        return fail("自进化功能已关闭", 403)
    result = await service.curator_run(body.session_id)
    return ok(result, "整理完成")


@router.get("/evolution/export")
async def export_data():
    return ok(_service().export_data())


@router.post("/evolution/import")
async def import_data(body: ImportBody):
    payload = body.payload or body.data or {}
    if not isinstance(payload, dict):
        return fail("无效的导入数据", 400)
    result = _service().import_data(payload)
    return ok(result, "导入完成")
