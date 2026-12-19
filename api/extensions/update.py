from __future__ import annotations

import asyncio
import threading

from fastapi import APIRouter
from pydantic import BaseModel

from configs.configs import DATA_DIR, prefix
from core import update_reminder, updater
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


def _start_restart_worker() -> None:
    thread = threading.Thread(
        target=updater.restart_service,
        args=(DATA_DIR,),
        name="haoyuan-restarter",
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


@router.post("/update/restart")
async def restart_update(body: ApplyBody):
    """Restart the local service only (no network pull, no dependency/build step)."""
    if not body.confirm:
        return fail("需要确认后才能重启", 400)
    if updater.is_update_running(DATA_DIR):
        return fail("更新正在进行中", 409)
    _start_restart_worker()
    return ok({"started": True, "state": updater.read_state(DATA_DIR)})


@router.get("/update/reminder")
async def get_update_reminder():
    state = await asyncio.to_thread(update_reminder.read_reminder, DATA_DIR)
    return ok(state)


@router.post("/update/reminder/dismiss")
async def dismiss_update_reminder():
    state = await asyncio.to_thread(update_reminder.dismiss_reminder, DATA_DIR)
    return ok(state, "已设置不再询问")


@router.post("/update/reminder/check")
async def run_update_reminder_check():
    """Manually trigger the scheduled weekly check (also used by tests)."""
    state = await asyncio.to_thread(update_reminder.run_scheduled_check, DATA_DIR)
    return ok(state)
