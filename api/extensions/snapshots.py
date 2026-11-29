from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from configs.configs import prefix
from core.harness import get_harness
from extensions.common import fail, ok

router = APIRouter(prefix=prefix, tags=["snapshots"])


@router.get("/sessions/{session_id}/snapshots")
async def list_snapshots(session_id: str, limit: int = 200):
    harness = await get_harness()
    if not await harness.manager.get_session(session_id):
        return fail("session not found", 404)
    rows = await harness.storage.list_file_snapshots(session_id, limit=max(1, min(limit, 1000)))
    latest = await harness.storage.latest_file_snapshot_step(session_id)
    return ok({"snapshots": rows, "latest_step": latest})


@router.post("/sessions/{session_id}/snapshots/{snapshot_id}/revert")
async def revert_snapshot(session_id: str, snapshot_id: str):
    harness = await get_harness()
    if not await harness.manager.get_session(session_id):
        return fail("session not found", 404)
    message = await harness.snapshots.revert_snapshot(session_id, snapshot_id)
    if message == "snapshot not found":
        return fail(message, 404)
    await harness.events.emit(session_id, "snapshot.reverted", {"snapshot_id": snapshot_id, "message": message})
    return ok({"message": message})


@router.post("/sessions/{session_id}/revert")
async def revert_step(session_id: str, body: dict[str, Any] | None = None):
    harness = await get_harness()
    if not await harness.manager.get_session(session_id):
        return fail("session not found", 404)
    payload = body or {}
    step = payload.get("step")
    if step is not None:
        try:
            step = int(step)
        except (TypeError, ValueError):
            return fail("invalid step")
    messages = await harness.snapshots.revert_step(session_id, step)
    if not messages:
        return fail("no snapshots to revert", 404)
    await harness.events.emit(
        session_id,
        "snapshot.reverted",
        {"step": step, "messages": messages[:20]},
    )
    return ok({"step": step, "messages": messages})
