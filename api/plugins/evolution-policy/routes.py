from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from configs.configs import prefix
from extensions.common import fail, ok

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evo_policy_core as core  # noqa: E402

router = APIRouter(prefix=prefix, tags=["evolution-policy"])


class SettingsBody(BaseModel):
    enabled: bool | None = None
    auto_hints: bool | None = None
    min_samples: int | None = None
    low_success_threshold: float | None = None


@router.get("/evolution-policy/overview")
async def overview(limit: int = 40, offset: int = 0):
    return ok(core.get_service().overview(limit=limit, offset=offset))


@router.put("/evolution-policy/settings")
async def write_settings(body: SettingsBody):
    values: dict[str, Any] = {key: value for key, value in body.model_dump().items() if value is not None}
    return ok(core.get_service().update_settings(values), "策略层设置已保存")


@router.post("/evolution-policy/reset")
async def reset():
    if not core.get_service().active:
        return fail("策略层插件已关闭", 403)
    return ok(core.get_service().reset(), "策略层统计已清空")
