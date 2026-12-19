from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from core import updater

CHECK_WEEKDAY = 0  # Monday
CHECK_HOUR = 12
CHECK_MINUTE = 0
_SLEEP_CAP = 300.0


def next_check_time(now: datetime | None = None) -> datetime:
    """Next local Monday 12:00 (strictly in the future)."""
    current = now or datetime.now()
    days = (CHECK_WEEKDAY - current.weekday()) % 7
    target = current.replace(hour=CHECK_HOUR, minute=CHECK_MINUTE, second=0, microsecond=0) + timedelta(days=days)
    if target <= current:
        target += timedelta(days=7)
    return target


def _parse_time(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value or ""))
    except (TypeError, ValueError):
        return None


def _path(data_dir: Path) -> Path:
    return Path(data_dir) / "update_reminder.json"


def _defaults(data_dir: Path) -> dict[str, Any]:
    return {
        "last_check_at": "",
        "checked_week": "",
        "next_check_at": next_check_time().isoformat(timespec="seconds"),
        "available": False,
        "ask": False,
        "version": "",
        "current_version": "",
        "commit": "",
        "reason": "",
        "pending_restart": False,
        "dirty": False,
        "notice_id": "",
        "dismissed_version": "",
        "dismissed_at": "",
        "updated_at": "",
    }


def _read_raw(data_dir: Path) -> dict[str, Any]:
    try:
        data = json.loads(_path(data_dir).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(data_dir: Path, state: dict[str, Any]) -> dict[str, Any]:
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    state["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    path = _path(data_dir)
    temp = path.with_name(f".{path.name}.tmp")
    try:
        temp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, path)
    except OSError:
        try:
            path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError:
            pass
    return state


def _merge_defaults(data_dir: Path, raw: dict[str, Any]) -> dict[str, Any]:
    state = _defaults(data_dir)
    state.update(raw)
    if not _parse_time(state.get("next_check_at")):
        state["next_check_at"] = next_check_time().isoformat(timespec="seconds")
    return state


def read_reminder(data_dir: Path) -> dict[str, Any]:
    state = _merge_defaults(data_dir, _read_raw(data_dir))
    state["should_prompt"] = bool(state.get("ask") and state.get("available"))
    return state


def ensure_schedule(data_dir: Path) -> dict[str, Any]:
    raw = _read_raw(data_dir)
    state = _merge_defaults(data_dir, raw)
    if state.get("next_check_at") != raw.get("next_check_at"):
        _write(data_dir, state)
    return state


def week_key(now: datetime | None = None) -> str:
    current = now or datetime.now()
    monday = current - timedelta(days=current.weekday())
    return monday.date().isoformat()


def _matches_installed(state: dict[str, Any]) -> bool:
    info = updater._runtime_info(updater.current_root())
    version = str(info.get("version") or "")
    commit = str(info.get("commit") or "")
    target_version = str(state.get("version") or "")
    target_commit = str(state.get("commit") or "")
    if target_version and version:
        if updater._version_key(version) > updater._version_key(target_version):
            return True
        if version != target_version:
            return False
        if target_commit and commit:
            return target_commit == commit
        return True
    if target_commit and commit:
        return target_commit == commit
    return False


def resolve_after_boot(data_dir: Path) -> dict[str, Any]:
    """Clear a reminder once the restarting server actually boots with the update."""
    raw = _read_raw(data_dir)
    if not raw:
        return _merge_defaults(data_dir, raw)
    state = _merge_defaults(data_dir, raw)
    if not (state.get("available") or state.get("ask")):
        return state
    try:
        if _matches_installed(state):
            state.update(
                {
                    "available": False,
                    "ask": False,
                    "version": "",
                    "commit": "",
                    "reason": "",
                    "pending_restart": False,
                    "notice_id": "",
                }
            )
            _write(data_dir, state)
    except Exception:
        pass
    state["should_prompt"] = bool(state.get("ask") and state.get("available"))
    return state


def dismiss_reminder(data_dir: Path) -> dict[str, Any]:
    state = ensure_schedule(data_dir)
    state["ask"] = False
    state["dismissed_version"] = state.get("version") or ""
    state["dismissed_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    _write(data_dir, state)
    state["should_prompt"] = False
    return state


def run_scheduled_check(data_dir: Path) -> dict[str, Any]:
    """Run the weekly update check and arm/clear the startup reminder."""
    state = ensure_schedule(data_dir)
    now = datetime.now()
    try:
        result = updater.check_update(fetch=True, data_dir=data_dir)
    except Exception as exc:  # noqa: BLE001
        state["last_check_at"] = now.isoformat(timespec="seconds")
        state["checked_week"] = week_key(now)
        state["next_check_at"] = next_check_time(now).isoformat(timespec="seconds")
        state["reason"] = f"检查更新失败：{type(exc).__name__}"
        return _write(data_dir, state)

    current = result.get("current") or {}
    latest = result.get("latest") or {}
    reason = str(result.get("reason") or "")
    available = bool(result.get("available"))
    network_failed = (not latest.get("version") and not latest.get("commit")) or reason.startswith("无法连接")
    state.update(
        {
            "last_check_at": now.isoformat(timespec="seconds"),
            "checked_week": week_key(now),
            "next_check_at": next_check_time(now).isoformat(timespec="seconds"),
            "current_version": str(current.get("version") or ""),
            "dirty": bool(current.get("dirty")),
        }
    )
    if available:
        version = str(latest.get("version") or current.get("version") or "")
        commit = str(latest.get("commit") or "")
        notice_id = f"{week_key(now)}-{version or commit[:8]}-{commit[:8]}"
        state.update(
            {
                "available": True,
                "ask": True,
                "version": version,
                "commit": commit,
                "reason": reason or "发现新版本",
                "pending_restart": bool(result.get("pending_restart")),
                "notice_id": notice_id,
                "dismissed_version": "",
                "dismissed_at": "",
            }
        )
    elif network_failed and state.get("ask"):
        # Keep the previous valid reminder when the update source is temporarily unreachable.
        pass
    else:
        state.update(
            {
                "available": False,
                "ask": False,
                "version": "",
                "commit": "",
                "reason": reason,
                "pending_restart": False,
                "notice_id": "",
                "dismissed_version": "",
                "dismissed_at": "",
            }
        )
    _write(data_dir, state)
    state["should_prompt"] = bool(state.get("ask") and state.get("available"))
    return state


async def _scheduler_loop(data_dir: Path) -> None:
    while True:
        try:
            state = await asyncio.to_thread(ensure_schedule, data_dir)
            target = _parse_time(state.get("next_check_at")) or next_check_time()
            now = datetime.now()
            if now >= target:
                if not updater.UPDATE_LOCK.locked():
                    await asyncio.to_thread(run_scheduled_check, data_dir)
                    state = await asyncio.to_thread(ensure_schedule, data_dir)
                    target = _parse_time(state.get("next_check_at")) or next_check_time()
                    now = datetime.now()
                else:
                    await asyncio.sleep(15)
                    continue
            wait = max(1.0, (target - now).total_seconds())
            await asyncio.sleep(min(wait, _SLEEP_CAP))
        except asyncio.CancelledError:
            raise
        except Exception:
            await asyncio.sleep(60)


def start_scheduler(data_dir: Path) -> asyncio.Task:
    return asyncio.create_task(_scheduler_loop(Path(data_dir)))


async def stop_scheduler(task: asyncio.Task | None) -> None:
    if not task:
        return
    task.cancel()
    try:
        await task
    except (asyncio.CancelledError, Exception):
        pass
