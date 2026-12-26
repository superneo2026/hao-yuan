from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from configs.configs import prefix
from extensions.common import fail, ok

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evo_architecture_core as core  # noqa: E402

router = APIRouter(prefix=prefix, tags=["evolution-architecture"])


class SettingsBody(BaseModel):
    enabled: bool | None = None
    active_profile: str | None = None
    auto_suggest: bool | None = None


class AssignBody(BaseModel):
    task_type: str
    profile: str = ""


@router.get("/evolution-architecture/overview")
async def overview():
    return ok(core.get_service().overview())


@router.put("/evolution-architecture/settings")
async def write_settings(body: SettingsBody):
    values: dict[str, Any] = {key: value for key, value in body.model_dump().items() if value is not None}
    try:
        return ok(core.get_service().update_settings(values), "架构层设置已保存")
    except ValueError as exc:
        return fail(str(exc), 400)


@router.post("/evolution-architecture/assign")
async def assign(body: AssignBody):
    try:
        return ok(core.get_service().assign(body.task_type, body.profile), "任务类型架构已更新")
    except ValueError as exc:
        return fail(str(exc), 400)


@router.post("/evolution-architecture/suggestions/{sid}/apply")
async def apply_suggestion(sid: int):
    try:
        return ok(core.get_service().resolve_suggestion(sid, True), "已应用架构建议")
    except ValueError as exc:
        return fail(str(exc), 400)


@router.post("/evolution-architecture/suggestions/{sid}/reject")
async def reject_suggestion(sid: int):
    try:
        return ok(core.get_service().resolve_suggestion(sid, False), "已拒绝架构建议")
    except ValueError as exc:
        return fail(str(exc), 400)


@router.post("/evolution-architecture/rollback")
async def rollback():
    try:
        return ok(core.get_service().rollback(), "架构配置已回滚")
    except ValueError as exc:
        return fail(str(exc), 400)
