from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evo_architecture_core as core  # noqa: E402


def register(ctx) -> None:
    service = core.get_service()
    service.bind(ctx.harness)
    service.active = core.ArchitectureService.env_enabled()
    if not service.active:
        return
    ctx.on("prompt.context", service.prompt_context)
    ctx.on("session.finished", lambda session_id: ctx.create_task(service.on_session_finished(session_id)))


async def startup(ctx) -> None:
    service = core.get_service()
    service.bind(ctx.harness)
    service.active = core.ArchitectureService.env_enabled()
    if not service.active:
        return
    if not service._subscribed:
        async def sink(session_id: str, event_type: str, payload: dict):
            await service.on_event(session_id, event_type, payload)

        ctx.events.subscribe(sink)
        service._subscribed = True


async def shutdown(ctx) -> None:
    core.get_service().active = False
    return None
