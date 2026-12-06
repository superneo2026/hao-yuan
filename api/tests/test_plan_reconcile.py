from __future__ import annotations

import asyncio
import json

from core.harness import harness_instance


def _seed_plan(harness, steps):
    session = asyncio.run(
        harness.manager.create_session(
            kind="plan",
            title="reconcile",
            provider="mock",
            model="mock-deterministic",
            workspace="",
        )
    )
    plan = {"title": "p", "steps": steps}
    encoded = json.dumps(plan, ensure_ascii=False)
    asyncio.run(harness.storage.update_session(session["id"], plan=encoded))
    session["plan"] = encoded
    return session


def _saved_steps(harness, session_id):
    row = asyncio.run(
        harness.storage._one("SELECT plan FROM sessions WHERE id=?", (session_id,))
    )
    return json.loads(row["plan"])["steps"]


def test_done_closes_pending_and_doing_steps(client):
    harness = harness_instance()
    session = _seed_plan(
        harness,
        [
            {"t": "a", "s": "done", "note": ""},
            {"t": "b", "s": "pending", "note": ""},
            {"t": "c", "s": "doing", "note": "in flight"},
        ],
    )
    asyncio.run(harness.runtime._reconcile_plan(session, "done"))
    steps = _saved_steps(harness, session["id"])
    assert [step["s"] for step in steps] == ["done", "done", "done"]
    assert "auto-closed" in steps[1]["note"]
    assert "auto-closed" in steps[2]["note"]
    assert steps[2]["note"].startswith("in flight")


def test_error_marks_doing_failed_and_pending_skipped(client):
    harness = harness_instance()
    session = _seed_plan(
        harness,
        [
            {"t": "a", "s": "done", "note": ""},
            {"t": "b", "s": "doing", "note": ""},
            {"t": "c", "s": "pending", "note": ""},
        ],
    )
    asyncio.run(harness.runtime._reconcile_plan(session, "error"))
    steps = _saved_steps(harness, session["id"])
    assert [step["s"] for step in steps] == ["done", "failed", "skipped"]


def test_no_plan_is_a_noop(client):
    harness = harness_instance()
    session = asyncio.run(
        harness.manager.create_session(
            kind="plan",
            title="empty",
            provider="mock",
            model="mock-deterministic",
            workspace="",
        )
    )
    asyncio.run(harness.runtime._reconcile_plan(session, "done"))
    row = asyncio.run(
        harness.storage._one("SELECT plan FROM sessions WHERE id=?", (session["id"],))
    )
    assert not (row["plan"] or "")
