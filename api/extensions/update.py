from __future__ import annotations

import asyncio
import threading

from fastapi import APIRouter
from pydantic import BaseModel

from configs.configs import DATA_DIR, prefix
from core import updater
from extensions.common import fail, ok

router = APIRouter(prefix=prefix, tags=["update"])


class ApplyBody(BaseModel):
    confirm: bool = False
    force: bool = False


def _start_worker(force: bool = False) -> None:
    thread = threading.Thread(
        target=updater.apply_update,
        args=(DATA_DIR, force),
        name="haoyuan-updater",
        daemon=True,
    )
    thread.start()


@router.get("/update/check")
async def check_update(force: bool = False):
    result = await asyncio.to_thread(updater.check_update, True, DATA_DIR)
    if force:
        result["force"] = True
    return ok(result)


@router.post("/update/apply")
async def apply_update(body: ApplyBody):
    if not body.confirm:
        return fail("需要确认后才能更新", 400)
    if updater.is_update_running(DATA_DIR):
        return fail("更新正在进行中", 409)
    _start_worker(body.force)
    return ok({"started": True, "force": body.force, "state": updater.read_state(DATA_DIR)})


@router.get("/update/status")
async def update_status():
    return ok(updater.read_state(DATA_DIR))
