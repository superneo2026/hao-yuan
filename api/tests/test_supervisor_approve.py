from __future__ import annotations

import asyncio
import json
from pathlib import Path

from core.storage import Storage, now
from harness import supervisor


class FakeEvents:
    def __init__(self, storage):
        self.storage = storage

    async def emit(self, session_id, event_type, payload=None, run_id=""):
        await self.storage._write(
            "INSERT INTO events(session_id, run_id, type, payload, created_at) VALUES (?,?,?,?,?)",
            (session_id, run_id, event_type, json.dumps(payload or {}), now()),
        )


class FakeManager:
    def __init__(self, storage):
        self.storage = storage

    async def resolve_approval(self, approval_id, approved, reason="", resolver="local"):
        return await self.storage.resolve_approval(approval_id, approved, reason, resolver)


class FakeHarness:
    def __init__(self, storage):
        self.storage = storage
        self.events = FakeEvents(storage)
        self.manager = FakeManager(storage)


def _run(coro):
    return asyncio.run(coro)


async def _waiting_session_with_approval(storage, title):
    session = await storage.create_session(kind="dev", title=title, provider="mock", model="m")
    await storage.update_session(session["id"], status="waiting_input")
    await storage.create_approval(
        session_id=session["id"],
        run_id="r1",
        call_id="c1",
        tool="write_file",
        args={"path": "a.txt", "content": "hi"},
        preview="write a.txt",
    )
    return session


def test_supervisor_approves_waiting_session(tmp_path):
    async def scenario():
        storage = Storage(Path(tmp_path) / "approve.db")
        await storage.init()
        session = await _waiting_session_with_approval(storage, "T")
        harness = FakeHarness(storage)

        result = await supervisor.act(harness, session["id"], "approve")
        assert result["ok"] is True
        assert result["approvals"] == 1

        pending = await storage.list_approvals(status="pending", session_id=session["id"])
        assert pending == []
        approved = await storage.list_approvals(status="approved", session_id=session["id"])
        assert len(approved) == 1
        assert approved[0]["resolver"] == "supervisor"

    _run(scenario())


def test_supervisor_rejects_waiting_session(tmp_path):
    async def scenario():
        storage = Storage(Path(tmp_path) / "reject.db")
        await storage.init()
        session = await _waiting_session_with_approval(storage, "T")
        harness = FakeHarness(storage)

        result = await supervisor.act(harness, session["id"], "reject")
        assert result["ok"] is True
        rejected = await storage.list_approvals(status="rejected", session_id=session["id"])
        assert len(rejected) == 1

    _run(scenario())


def test_supervisor_approves_all_waiting_sessions(tmp_path):
    async def scenario():
        storage = Storage(Path(tmp_path) / "approve_all.db")
        await storage.init()
        first = await _waiting_session_with_approval(storage, "A")
        second = await _waiting_session_with_approval(storage, "B")
        harness = FakeHarness(storage)

        result = await supervisor.act(harness, "all", "approve")
        assert result["ok"] is True
        assert result["approvals"] == 2
        assert set(result["sessions"]) == {first["id"], second["id"]}

    _run(scenario())


def test_supervisor_approve_without_pending(tmp_path):
    async def scenario():
        storage = Storage(Path(tmp_path) / "empty.db")
        await storage.init()
        session = await storage.create_session(kind="dev", title="T", provider="mock", model="m")
        await storage.update_session(session["id"], status="waiting_input")
        harness = FakeHarness(storage)

        result = await supervisor.act(harness, session["id"], "approve")
        assert result["ok"] is False
        assert result["message"] == "no pending approval"

    _run(scenario())


def test_supervisor_accepts_session_prefix(tmp_path):
    async def scenario():
        storage = Storage(Path(tmp_path) / "prefix.db")
        await storage.init()
        session = await _waiting_session_with_approval(storage, "T")
        harness = FakeHarness(storage)

        result = await supervisor.act(harness, session["id"][:8], "approve")
        assert result["ok"] is True
        assert result["approvals"] == 1

    _run(scenario())
