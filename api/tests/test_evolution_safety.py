from __future__ import annotations

import asyncio

from plugins.evolution.service import EvolutionService


class _FakeStorage:
    def __init__(self, session, messages):
        self._session = session
        self._messages = messages

    async def get_session(self, _session_id):
        return self._session

    async def list_messages(self, _session_id, limit=5000):
        return self._messages


class _FakeHarness:
    def __init__(self, session, messages):
        self.storage = _FakeStorage(session, messages)


def _service(tmp_path, session, last_user="记住以后回答先给结论"):
    service = EvolutionService(tmp_path)
    service.bind(_FakeHarness(session, [{"role": "user", "content": last_user}]))
    return service


def test_evolution_auto_write_defaults_to_off(tmp_path):
    service = EvolutionService(tmp_path)
    cfg = service.settings()
    assert cfg["memory_auto"] is False
    assert cfg["skills_auto"] is False


def test_failed_contract_session_is_never_learned(tmp_path):
    session = {
        "id": "s-failed",
        "status": "done",
        "workspace": "",
        "delivery_json": (
            '{"status":"partial","contract":{"ok":false,"issues":["port 8099 is outside range"]},'
            '"completion":{"status":"incomplete","checks":[{"name":"deploy_contract","ok":false}]}}'
        ),
    }
    service = _service(tmp_path, session)
    result = asyncio.run(service.process_session("s-failed"))
    assert result["success"] is False
    assert result["verified"] is False
    assert result["memories"] == 0 and result["skills"] == 0 and result["proposals"] == 0
    assert service.store.list_memories() == []
    assert service.store.list_proposals(status="pending") == []


def test_verified_session_only_creates_proposals_when_auto_is_off(tmp_path):
    session = {
        "id": "s-ok",
        "status": "done",
        "workspace": "",
        "delivery_json": '{"status":"done","contract":{"ok":true},"completion":{"status":"done","checks":[{"name":"deliverable_written","ok":true}]}}',
    }
    service = _service(tmp_path, session, last_user="记住以后回答先给结论，再给细节")
    # Seed signals like a real route + tool sequence would.
    service.store.add_signal(
        "s-ok", "", "route", {"task_type": "feature", "kind": "dev", "casual": False, "qa": False, "inspect": False}
    )
    for tool in ("read_file", "apply_patch", "run_shell"):
        service.store.add_signal("s-ok", "", "tool.start", {"tool": tool})
    service.store.add_signal("s-ok", "", "tool.start", {"tool": "run_shell", "command": "python -m pytest -q"})
    result = asyncio.run(service.process_session("s-ok"))
    assert result["success"] is True
    assert result["verified"] is True
    # Default (auto off): candidate memory/skill are staged for approval, not activated.
    assert result["memories"] == 0 and result["skills"] == 0
    assert result["proposals"] >= 1
    assert service.store.list_memories() == []
