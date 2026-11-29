from __future__ import annotations

import asyncio
import uuid
from typing import Any, Awaitable

from core.jobs import JobManager


class SubagentManager:
    """Runs ``task(background=true)`` subagents without blocking the parent turn.

    A finished subagent pushes a ``[system subagent.finished]`` notice into the
    same queue used by background shell jobs; the runtime injects it into the
    parent's next model step (or the next user turn if the parent already ended).
    """

    def __init__(self, harness: Any):
        self.harness = harness
        self.tasks: dict[str, asyncio.Task[None]] = {}

    def start(
        self,
        session_id: str,
        description: str,
        work: Awaitable[str],
    ) -> str:
        subagent_id = "sa_" + uuid.uuid4().hex[:12]
        task = asyncio.create_task(
            self._watch(subagent_id, session_id, description, work)
        )
        self.tasks[subagent_id] = task
        return subagent_id

    async def _watch(
        self,
        subagent_id: str,
        session_id: str,
        description: str,
        work: Awaitable[str],
    ) -> None:
        try:
            text = await work
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # a background failure must still notify the parent
            text = f"[subagent {description}] failed: {type(exc).__name__}: {exc}"
        finally:
            self.tasks.pop(subagent_id, None)
        note = (
            f"[system subagent.finished] {subagent_id} ({description}) finished.\n"
            f"{str(text)[:6000]}"
        )
        jobs = getattr(self.harness, "jobs", None)
        if isinstance(jobs, JobManager):
            jobs.notify(session_id, note)
        try:
            await self.harness.events.emit(
                session_id,
                "subagent.finished",
                {"subagent_id": subagent_id, "description": description, "text": str(text)[:1200]},
            )
        except Exception:
            pass

    def running(self, session_id: str | None = None) -> list[str]:
        return list(self.tasks)

    async def shutdown(self) -> None:
        for task in list(self.tasks.values()):
            task.cancel()
        for task in list(self.tasks.values()):
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        self.tasks.clear()
