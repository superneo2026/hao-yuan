from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from configs.configs import prefix
from extensions.common import fail, ok

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evo_model_core as core  # noqa: E402

router = APIRouter(prefix=prefix, tags=["evolution-model"])


class SettingsBody(BaseModel):
    enabled: bool | None = None
    auto_collect: bool | None = None
    base_model: str | None = None
    local_endpoint: str | None = None


@router.get("/evolution-model/overview")
async def overview():
    return ok(core.get_service().overview())


@router.get("/evolution-model/samples")
async def samples(limit: int = 50, offset: int = 0):
    return ok(core.get_service().samples(limit, offset=offset))


@router.put("/evolution-model/settings")
async def write_settings(body: SettingsBody):
    values: dict[str, Any] = {key: value for key, value in body.model_dump().items() if value is not None}
    return ok(core.get_service().update_settings(values), "模型层设置已保存")


@router.post("/evolution-model/export")
async def export_samples():
    if not core.get_service().active:
        return fail("模型层插件已关闭", 403)
    return ok(core.get_service().export_jsonl(), "经验样本已导出")


@router.post("/evolution-model/train")
async def train():
    if not core.get_service().active:
        return fail("模型层插件已关闭", 403)
    return ok(core.get_service().train_demo(), core.PENDING_NOTE)


@router.post("/evolution-model/clear")
async def clear():
    if not core.get_service().active:
        return fail("模型层插件已关闭", 403)
    return ok(core.get_service().clear_samples(), "模型层样本已清空")
