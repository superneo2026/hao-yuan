from __future__ import annotations

from core.contracts import ToolContext, ToolSpec
from plugins.evolution.service import get_service


def register(ctx) -> None:
    service = get_service()
    service.bind(ctx.harness)
    service.active = service.global_enabled()
    if not service.global_enabled():
        return
    ctx.register_tool(
        ToolSpec(
            name="memory",
            description=(
                "Long-term memory for user preferences, corrections, and project conventions. "
                "Actions: add (save a durable fact), search (find relevant memories), patch (edit by id), remove (delete by id/content). "
                "Use scope=project for facts that only apply to the current workspace, otherwise scope=user. Never store secrets or passwords."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["add", "search", "patch", "remove"]},
                    "content": {"type": "string"},
                    "query": {"type": "string"},
                    "id": {"type": "string"},
                    "scope": {"type": "string", "enum": ["user", "project", "auto"]},
                },
                "required": ["action"],
            },
            risk="low",
            side_effect="write",
            readonly=False,
            confirm=False,
        ),
        _memory_tool,
    )
    ctx.register_tool(
        ToolSpec(
            name="learn_skill",
            description=(
                "Turn a verified, reusable workflow from the current session into a local skill (SKILL.md). "
                "Provide name/title/description/body (or an explicit instruction); the skill is written to the local AI skill library "
                "and requires approval before activation."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "triggers": {"type": "array", "items": {"type": "string"}},
                    "kinds": {"type": "array", "items": {"type": "string"}},
                    "body": {"type": "string"},
                },
            },
            risk="high",
            side_effect="write",
            readonly=False,
            confirm=True,
        ),
        _learn_tool,
    )
    ctx.on("prompt.context", service.prompt_context)
    ctx.on("session.finished", lambda session_id: ctx.create_task(service.on_session_finished(session_id)))


async def startup(ctx) -> None:
    service = get_service()
    service.bind(ctx.harness)
    if not service.global_enabled():
        service.active = False
        return
    service.active = True
    if not service._subscribed:
        async def sink(session_id: str, event_type: str, payload: dict):
            await service.on_event(session_id, event_type, payload)

        ctx.events.subscribe(sink)
        service._subscribed = True
    try:
        service.decay()
    except Exception:
        pass


async def shutdown(ctx) -> None:
    service = get_service()
    service.active = False


def _memory_tool(ctx: ToolContext, args: dict) -> dict:
    service = get_service()
    return service.tool_memory(args or {}, workspace=getattr(ctx, "workspace", "") or "")


def _learn_tool(ctx: ToolContext, args: dict) -> dict:
    service = get_service()
    return service.tool_learn(args or {}, session_id=getattr(ctx, "session_id", "") or "", workspace=getattr(ctx, "workspace", "") or "")
