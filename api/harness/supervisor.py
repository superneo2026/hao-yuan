from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime
from typing import Any

from core import self_restart
from configs.configs import (
    SUPERVISOR_AUTO_CANCEL_SEC,
    SUPERVISOR_AUTO_RESUME,
    SUPERVISOR_INTERVAL,
    SUPERVISOR_NO_PROGRESS_REPEAT,
    SUPERVISOR_RESUME_BACKOFF_SEC,
    SUPERVISOR_RESUME_KEYWORDS,
    SUPERVISOR_RESUME_MAX,
    SUPERVISOR_RESUME_MAX_BACKOFF_SEC,
    SUPERVISOR_STALE_SEC,
)


_RESUME_STATE: dict[str, dict[str, float]] = {}


def _resumable_error(error: str) -> bool:
    text = (error or "").lower()
    return any(keyword.lower() in text for keyword in SUPERVISOR_RESUME_KEYWORDS)


def _resume_delay(attempts: int) -> float:
    if SUPERVISOR_RESUME_BACKOFF_SEC <= 0:
        return 0.0
    delay = SUPERVISOR_RESUME_BACKOFF_SEC * (2 ** max(0, attempts - 1))
    return min(delay, SUPERVISOR_RESUME_MAX_BACKOFF_SEC)


def reset_resume_state(session_id: str | None = None) -> None:
    if session_id is None:
        _RESUME_STATE.clear()
    else:
        _RESUME_STATE.pop(session_id, None)


async def _auto_resume(harness, item: dict[str, Any]) -> bool:
    """Resume an interrupted long-running session with backoff."""
    if not SUPERVISOR_AUTO_RESUME or item.get("health") != "error":
        return False
    session_id = item["id"]
    if not _resumable_error(item.get("error") or item.get("reason") or ""):
        return False
    state = _RESUME_STATE.setdefault(session_id, {"attempts": 0.0, "next_at": 0.0})
    current = time.time()
    if current < state["next_at"]:
        return False
    if SUPERVISOR_RESUME_MAX > 0 and state["attempts"] >= SUPERVISOR_RESUME_MAX:
        state["next_at"] = current + SUPERVISOR_RESUME_MAX_BACKOFF_SEC
        await harness.events.emit(
            session_id,
            "supervisor.alert",
            {
                "health": "resume-exhausted",
                "reason": f"auto-resume stopped after {int(state['attempts'])} attempts",
                "attempts": int(state["attempts"]),
            },
        )
        return False
    session = await harness.storage.get_session(session_id)
    if not session or session.get("status") != "error":
        return False
    harness.manager.mark_resume(session_id)
    await harness.storage.update_session(session_id, status="idle", error="")
    if not harness.manager.enqueue(session_id):
        return False
    state["attempts"] += 1
    delay = _resume_delay(int(state["attempts"]))
    state["next_at"] = current + delay
    await harness.events.emit(
        session_id,
        "supervisor.alert",
        {
            "health": "auto-resumed",
            "reason": (item.get("error") or item.get("reason") or "resumed")[:120],
            "attempt": int(state["attempts"]),
            "backoff_sec": delay,
        },
    )
    return True


async def _cancel_stale(harness, session_id: str, reason: str = "stale: no progress") -> None:
    await harness.manager.cancel(session_id)
    deadline = time.time() + 15
    while harness.manager.is_active(session_id) and time.time() < deadline:
        await asyncio.sleep(0.2)
    await harness.storage.update_session(session_id, status="error", error=reason)
    await harness.events.emit(
        session_id,
        "supervisor.alert",
        {"health": "cancelled", "reason": reason},
    )


def _parse_ts(value: str) -> float:
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").timestamp()
    except (ValueError, TypeError):
        return 0.0


async def session_health(
    storage,
    session: dict[str, Any],
    *,
    last_event_row: dict[str, Any] | None = None,
    first_message_row: dict[str, Any] | None = None,
    prefetched: bool = False,
) -> dict[str, Any]:
    session_id = session["id"]
    last = last_event_row if prefetched else await storage.last_event(session_id)
    last_type = (last or {}).get("type", "")
    last_ts = _parse_ts((last or {}).get("created_at", "")) if last else 0.0
    idle_sec = int(datetime.now().timestamp() - last_ts) if last_ts else -1
    plan_done = plan_total = 0
    try:
        plan = json.loads(session.get("plan") or "{}")
        steps = plan.get("steps") or []
        plan_total = len(steps)
        plan_done = sum(1 for step in steps if step.get("s") == "done")
    except (ValueError, TypeError):
        pass
    health = "ok"
    reason = ""
    status = session.get("status")
    if status == "running" and idle_sec > SUPERVISOR_STALE_SEC:
        health = "stale"
        reason = f"running with no events for {idle_sec // 60} minutes"
    elif status == "running":
        # Events can keep flowing while the agent loops on the same call. Look for
        # repeated (tool,args) signatures so a busy-but-stuck run is flagged too.
        try:
            starts = await storage.recent_tool_starts(session_id, limit=24)
        except Exception:
            starts = []
        signatures: dict[str, int] = {}
        for row in starts:
            payload = row.get("payload") or {}
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except (ValueError, TypeError):
                    payload = {}
            tool = str(payload.get("tool") or "")
            if not tool:
                continue
            try:
                key = tool + ":" + json.dumps(payload.get("args"), ensure_ascii=False, sort_keys=True)
            except (TypeError, ValueError):
                key = tool + ":" + str(payload.get("args"))
            signatures[key] = signatures.get(key, 0) + 1
        if signatures and max(signatures.values()) >= SUPERVISOR_NO_PROGRESS_REPEAT:
            health = "stale"
            reason = "no progress: repeating identical tool calls"
    elif status == "error":
        health = "error"
        reason = (session.get("error") or "task failed")[:120]
    elif status == "waiting_input":
        health = "waiting"
        reason = "waiting for approval"
    first = first_message_row if prefetched else await storage.first_user_message(session_id)
    try:
        skills = json.loads(session.get("skills_used") or "[]")
    except (ValueError, TypeError):
        skills = []
    return {
        "id": session_id,
        "kind": session.get("kind"),
        "title": session.get("title"),
        "status": status,
        "health": health,
        "reason": reason,
        "error": session.get("error") or "",
        "first_question": (first or {}).get("content", "")[:60] if first else "",
        "skills_used": skills,
        "last_event": last_type,
        "idle_sec": idle_sec,
        "plan_done": plan_done,
        "plan_total": plan_total,
        "context_tokens": session.get("context_tokens") or 0,
        "workspace": session.get("workspace") or "",
        "updated_at": session.get("updated_at"),
    }


def alert_signature(item: dict[str, Any]) -> str:
    """用来判断“同一个告警”的指纹；情况变化后会重新提醒。

    不要包含 last_event：忽略告警本身会追加 supervisor.action 事件，
    若把最后事件放进指纹，忽略后快照会对不上而反复出现。
    """
    return "|".join(str(item.get(key) or "") for key in ("health", "status", "error", "updated_at"))


async def _load_acks(storage) -> dict[str, str]:
    try:
        rows = await storage._fetch("SELECT session_id, signature FROM supervisor_acks")
    except Exception:
        return {}
    return {row["session_id"]: row["signature"] for row in rows}


async def snapshot(storage) -> dict[str, Any]:
    rows = await storage._fetch(
        "SELECT * FROM sessions WHERE status != 'archived' AND (hidden=0 OR status IN ('running','queued','waiting_input'))"
        " ORDER BY updated_at DESC"
    )
    session_ids = [str(row.get("id") or "") for row in rows if row.get("id")]
    last_events: dict[str, dict[str, Any]] = {}
    first_messages: dict[str, dict[str, Any]] = {}
    if session_ids:
        try:
            last_events = await storage.last_events_by_sessions(session_ids)
        except Exception as exc:
            logging.getLogger(__name__).warning("supervisor last-event batch failed: %s", exc)
        try:
            first_messages = await storage.first_user_messages_by_sessions(session_ids)
        except Exception as exc:
            logging.getLogger(__name__).warning("supervisor first-message batch failed: %s", exc)
    items = []
    for row in rows:
        session_id = str(row.get("id") or "")
        prefetched = session_id in last_events or session_id in first_messages
        try:
            items.append(
                await session_health(
                    storage,
                    row,
                    last_event_row=last_events.get(session_id),
                    first_message_row=first_messages.get(session_id),
                    prefetched=prefetched,
                )
            )
        except Exception as exc:
            logging.getLogger(__name__).warning("supervisor health failed for %s: %s", row.get("id"), exc)
    acks = await _load_acks(storage)
    for item in items:
        item["acknowledged"] = item["health"] in ("stale", "error") and acks.get(item["id"]) == alert_signature(item)
    alerts = [item for item in items if item["health"] in ("stale", "error") and not item["acknowledged"]]
    acknowledged = sum(1 for item in items if item.get("acknowledged"))
    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "stale_sec": SUPERVISOR_STALE_SEC,
        "summary": {
            "total": len(items),
            "active": sum(1 for item in items if item["status"] in ("running", "queued")),
            "waiting": sum(1 for item in items if item["health"] == "waiting"),
            "alerts": len(alerts),
            "acknowledged": acknowledged,
            "done": sum(1 for item in items if item["status"] == "done"),
        },
        "alerts": alerts,
        "items": items,
    }


async def _find_session(harness, session_id: str) -> dict[str, Any] | None:
    """Look up a session, accepting a unique id prefix for convenience."""
    session = await harness.storage.get_session(session_id)
    if session:
        return session
    if session_id in ("*", "all"):
        return None
    try:
        rows = await harness.storage._fetch(
            "SELECT * FROM sessions WHERE id LIKE ? LIMIT 2", (f"{session_id}%",)
        )
    except Exception:
        return None
    return rows[0] if len(rows) == 1 else None


async def _resolve_pending(harness, session_id: str, approved: bool, reason: str) -> int:
    approvals = await harness.storage.list_approvals(status="pending", session_id=session_id)
    for approval in approvals:
        await harness.manager.resolve_approval(approval["id"], approved, reason, "supervisor")
    if approved and approvals:
        session = await harness.storage.get_session(session_id)
        is_active = getattr(harness.manager, "is_active", None)
        active = is_active(session_id) if callable(is_active) else True
        if session and session.get("status") == "waiting_input" and not active:
            # The run that asked for approval is gone; keep the session resumable.
            await harness.storage.update_session(
                session_id, status="error", error="approval resolved but run not active"
            )
    return len(approvals)


async def act(harness, session_id: str, action: str) -> dict[str, Any]:
    if action in ("approve", "reject"):
        approved = action == "approve"
        reason = "supervisor approved" if approved else "supervisor rejected"
        if session_id in ("*", "all"):
            rows = await harness.storage._fetch("SELECT id FROM sessions WHERE status='waiting_input'")
            targets = [row["id"] for row in rows]
        else:
            session = await _find_session(harness, session_id)
            targets = [session["id"]] if session else []
        total = 0
        resolved: list[str] = []
        for sid in targets:
            count = await _resolve_pending(harness, sid, approved, reason)
            if count:
                total += count
                resolved.append(sid)
        if not total:
            return {"ok": False, "message": "no pending approval"}
        message = f"{total} approval(s) {'approved' if approved else 'rejected'}"
        for sid in resolved:
            await harness.events.emit(
                sid, "supervisor.action", {"action": action, "ok": True, "message": message}
            )
        return {"ok": True, "message": message, "approvals": total, "sessions": resolved}

    if action == "ack" and session_id in ("*", "all"):
        snap = await snapshot(harness.storage)
        targets = list(snap.get("alerts") or [])
        acked_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for item in targets:
            await harness.storage._write(
                "INSERT INTO supervisor_acks(session_id, signature, acked_at) VALUES (?,?,?)"
                " ON CONFLICT(session_id) DO UPDATE SET signature=excluded.signature, acked_at=excluded.acked_at",
                (item["id"], alert_signature(item), acked_at),
            )
        message = f"{len(targets)} alert(s) acknowledged" if targets else "no alerts"
        for item in targets:
            await harness.events.emit(
                item["id"], "supervisor.action", {"action": action, "ok": True, "message": message}
            )
        return {
            "ok": True,
            "message": message,
            "alerts": len(targets),
            "sessions": [item["id"] for item in targets],
        }

    session = await _find_session(harness, session_id)
    if not session:
        return {"ok": False, "message": "session not found"}
    session_id = session["id"]
    if action == "cancel":
        ok = await harness.manager.cancel(session_id)
        message = "stopped" if ok else "no active task"
    elif action == "resume":
        if session["status"] != "error" or session.get("error") == "用户取消":
            return {"ok": False, "message": "only interrupted error sessions can resume"}
        harness.manager.mark_resume(session_id)
        await harness.storage.update_session(session_id, status="idle", error="", resume_count=0)
        ok = harness.manager.enqueue(session_id)
        message = "re-queued" if ok else "already active"
    elif action == "ack":
        health = await session_health(harness.storage, session)
        await harness.storage._write(
            "INSERT INTO supervisor_acks(session_id, signature, acked_at) VALUES (?,?,?)"
            " ON CONFLICT(session_id) DO UPDATE SET signature=excluded.signature, acked_at=excluded.acked_at",
            (session_id, alert_signature(health), datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )
        ok, message = True, "acknowledged"
    elif action == "unack":
        await harness.storage._write("DELETE FROM supervisor_acks WHERE session_id=?", (session_id,))
        ok, message = True, "unacknowledged"
    else:
        return {"ok": False, "message": f"unsupported action: {action}"}
    await harness.events.emit(session_id, "supervisor.action", {"action": action, "ok": bool(ok), "message": message})
    return {"ok": bool(ok), "message": message}


async def _apply_restart_request(harness) -> None:
    """Restart the host service only after every task has finished.

    The agent cannot restart the service from ``run_shell`` without killing its
    own run; ``core.self_restart`` turns those commands into this request. We
    apply it while idle so the restart is not followed by an auto-resume.
    """
    request = self_restart.read_request()
    if not request:
        return
    tasks = getattr(getattr(harness, "manager", None), "tasks", {}) or {}
    if any(task and not task.done() for task in tasks.values()):
        return
    jobs = getattr(getattr(harness, "jobs", None), "jobs", {}) or {}
    if any(getattr(job, "status", "") == "running" for job in jobs.values()):
        return
    try:
        active = await harness.storage._fetch(
            "SELECT id FROM sessions WHERE status IN ('running','queued','waiting_input') LIMIT 1"
        )
    except Exception:
        return
    if active:
        return
    if not self_restart.spawn_restart(str(request.get("service") or "")):
        return
    self_restart.clear_request()
    try:
        await harness.events.emit(
            "*",
            "system.restart",
            {
                "requested_at": request.get("requested_at"),
                "session_id": request.get("session_id"),
                "service": request.get("service"),
            },
        )
        await harness.events.flush()
    except Exception:
        pass


async def watch_loop(harness) -> None:
    while True:
        try:
            await asyncio.sleep(SUPERVISOR_INTERVAL)
            await _apply_restart_request(harness)
            snap = await snapshot(harness.storage)
            for item in snap["items"]:
                if item["id"] not in _RESUME_STATE:
                    continue
                progressing = item.get("status") == "done" or (
                    item.get("status") in ("running", "queued")
                    and item.get("idle_sec", -1) < SUPERVISOR_STALE_SEC
                )
                if progressing:
                    reset_resume_state(item["id"])
            for item in snap["alerts"]:
                no_progress = str(item.get("reason") or "").startswith("no progress")
                if item["health"] == "stale" and (
                    (SUPERVISOR_AUTO_CANCEL_SEC and item.get("idle_sec", 0) >= SUPERVISOR_AUTO_CANCEL_SEC)
                    or no_progress
                ):
                    reason = "no progress: repeating identical tool calls" if no_progress else "stale: no progress"
                    await _cancel_stale(harness, item["id"], reason=reason)
                    item = {**item, "health": "error", "error": reason}
                if item["health"] == "error":
                    await _auto_resume(harness, item)
            # 快照只需实时推送给前端，落库会在 events 表里堆积成 GB 级，改为只广播。
            await harness.events.emit("*", "supervisor.snapshot", snap, persist=False)
        except asyncio.CancelledError:
            raise
        except Exception:
            continue
