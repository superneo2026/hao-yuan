from __future__ import annotations

import asyncio

from core.events import EventBus


def test_high_frequency_events_do_not_fan_out_to_sinks():
    seen: list[tuple[str, str]] = []

    async def sink(session_id: str, event_type: str, payload: dict) -> None:
        seen.append((session_id, event_type))

    async def scenario() -> None:
        bus = EventBus(None)  # persistence is disabled in this test
        bus.subscribe(sink)
        for event_type in ("delta", "reasoning", "run.progress", "tool.progress"):
            await bus.emit("s1", event_type, {"text": "x"}, persist=False)
        await bus.emit("s1", "tool.start", {"tool": "write_file"}, persist=False)
        await asyncio.sleep(0.05)

    asyncio.run(scenario())
    assert seen == [("s1", "tool.start")]
