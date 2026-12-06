from __future__ import annotations

import asyncio
import json

from core.harness import harness_instance
from tools import plan as plan_tools

from tests.test_tools import ctx_for


def test_plan_task_moves_description_out_of_status(client, tmp_path):
    ctx = ctx_for(tmp_path)
    asyncio.run(
        plan_tools.plan_task(
            ctx,
            {
                "title": "t",
                "steps": [
                    {"t": "A", "s": "npm create vite / scaffold package.json"},
                    {"t": "B", "s": "done"},
                ],
            },
        )
    )
    plan = json.loads(ctx.session["plan"])
    assert plan["steps"][0]["s"] == "pending"
    assert "npm create vite" in plan["steps"][0]["note"]
    assert plan["steps"][1]["s"] == "done"


def test_update_plan_rejects_unknown_status(client, tmp_path):
    ctx = ctx_for(tmp_path)
    asyncio.run(plan_tools.plan_task(ctx, {"steps": ["a", "b"]}))
    message = asyncio.run(plan_tools.update_plan(ctx, {"index": 1, "status": "whatever"}))
    assert "Invalid status" in message


def test_reconcile_closes_stray_description_status(client):
    harness = harness_instance()
    session = asyncio.run(
        harness.manager.create_session(
            kind="plan",
            title="stray",
            provider="mock",
            model="mock-deterministic",
            workspace="",
        )
    )
    plan = {
        "title": "p",
        "steps": [
            {"t": "scaffold", "s": "npm create vite / install deps", "note": ""},
            {"t": "build", "s": "done", "note": ""},
        ],
    }
    encoded = json.dumps(plan, ensure_ascii=False)
    asyncio.run(harness.storage.update_session(session["id"], plan=encoded))
    session["plan"] = encoded
    asyncio.run(harness.runtime._reconcile_plan(session, "done"))
    row = asyncio.run(
        harness.storage._one("SELECT plan FROM sessions WHERE id=?", (session["id"],))
    )
    steps = json.loads(row["plan"])["steps"]
    assert steps[0]["s"] == "done"
    assert "npm create vite" in steps[0]["note"]
    assert "auto-closed" in steps[0]["note"]
    assert steps[1]["s"] == "done"
