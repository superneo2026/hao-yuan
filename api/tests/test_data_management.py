from __future__ import annotations

import asyncio
import sqlite3

import main
from core import storage as storage_mod


def test_data_overview_lists_tables(client):
    payload = client.get("/api/data/overview").json()
    assert payload["code"] == 200
    data = payload["data"]
    names = {item["name"] for item in data["tables"]}
    assert "sessions" in names
    assert "events" in names
    assert data["table_count"] >= 2
    assert data["page_size"] > 0
    assert data["db_size"] >= 0
    assert data["reclaimable_bytes"] >= 0
    assert data["effective_bytes"] >= 0


def test_data_overview_reports_accurate_db_path(client):
    from configs.configs import DB_PATH

    payload = client.get("/api/data/overview").json()
    assert payload["code"] == 200
    assert payload["data"]["db_path"] == str(DB_PATH)
    assert DB_PATH.is_file()


def test_data_rows_pagination(client):
    client.post("/api/sessions", json={"kind": "general", "title": "data management"})
    data = client.get("/api/data/rows", params={"table": "sessions", "page": 1, "page_size": 5}).json()["data"]
    assert data["table"] == "sessions"
    assert data["page_size"] == 5
    assert "id" in data["columns"]
    assert len(data["rows"]) <= 5
    assert data["pages"] >= 1


def test_data_rows_rejects_unknown_table(client):
    payload = client.get("/api/data/rows", params={"table": "does_not_exist"}).json()
    assert payload["code"] == 404


def test_cleanup_preview_skips_protected_and_requires_confirm(client):
    preview = client.post(
        "/api/data/cleanup",
        json={"keep_days": 7, "tables": ["settings", "events"], "dry_run": True},
    ).json()["data"]
    assert preview["dry_run"] is True
    by_table = {item["table"]: item for item in preview["results"]}
    assert by_table["settings"]["status"] == "skipped"

    blocked = client.post(
        "/api/data/cleanup",
        json={"keep_days": 7, "tables": ["events"], "dry_run": False},
    ).json()
    assert blocked["code"] == 400


def test_cleanup_deletes_rows_older_than_keep_days(client):
    async def seed():
        async with main.harness.storage.connect() as db:
            await db.execute(
                "INSERT INTO events(session_id, run_id, type, payload, created_at) VALUES (?,?,?,?,?)",
                ("s_old_test", "", "test.old", "{}", "2000-01-01 00:00:00"),
            )
            await db.commit()

    asyncio.run(seed())
    data = client.post(
        "/api/data/cleanup",
        json={"keep_days": 1, "tables": ["events"], "dry_run": False, "confirm": True},
    ).json()["data"]
    assert data["deleted"] >= 1
    assert all(item["status"] in {"ok", "truncate"} for item in data["results"])


def test_conversation_browser_lists_and_reads_messages(client):
    session = client.post("/api/sessions", json={"kind": "general", "title": "conv browser"}).json()["data"]
    session_id = session["id"]

    async def seed():
        await main.harness.storage.add_message(session_id, "", "user", "hello there")
        await main.harness.storage.add_message(session_id, "", "assistant", "hi, how can I help")

    asyncio.run(seed())

    listing = client.get("/api/data/conversations", params={"q": "conv browser", "page_size": 50}).json()["data"]
    item = next((row for row in listing["items"] if row["id"] == session_id), None)
    assert item is not None
    assert item["message_count"] >= 2

    detail = client.get(
        f"/api/data/conversations/{session_id}/messages", params={"tail": 1}
    ).json()["data"]
    assert detail["session"]["id"] == session_id
    roles = [message["role"] for message in detail["messages"]]
    assert "user" in roles and "assistant" in roles
    assert any("hello there" in (message.get("text") or "") for message in detail["messages"])


def test_conversation_includes_tool_steps(client):
    session = client.post("/api/sessions", json={"kind": "general", "title": "tool steps"}).json()["data"]
    session_id = session["id"]

    async def seed():
        async with main.harness.storage.connect() as db:
            await db.execute(
                "INSERT INTO messages(id, session_id, role, content, created_at) VALUES (?,?,?,?,?)",
                ("m_tool_user", session_id, "user", "run the checks", "2026-01-01 10:00:00"),
            )
            await db.execute(
                "INSERT INTO messages(id, session_id, role, content, tool_args, created_at)"
                " VALUES (?,?,?,?,?,?)",
                (
                    "m_tool_call",
                    session_id,
                    "assistant",
                    "",
                    '[{"id":"c1","type":"function","function":{"name":"run_shell","arguments":"{\\"command\\":\\"echo hi\\"}"}}]',
                    "2026-01-01 10:00:01",
                ),
            )
            await db.execute(
                "INSERT INTO messages(id, session_id, role, content, tool_name, tool_args, created_at)"
                " VALUES (?,?,?,?,?,?,?)",
                (
                    "m_tool_result",
                    session_id,
                    "tool",
                    '{"ok": true, "result": "hi\\n"}',
                    "run_shell",
                    '{"command":"echo hi"}',
                    "2026-01-01 10:00:02",
                ),
            )
            await db.commit()

    asyncio.run(seed())
    detail = client.get(f"/api/data/conversations/{session_id}/messages", params={"tail": 1}).json()["data"]
    roles = [message["role"] for message in detail["messages"]]
    assert "tool" in roles
    call = next(message for message in detail["messages"] if message["role"] == "assistant" and message.get("tool_calls"))
    assert call["tool_calls"][0]["name"] == "run_shell"
    tool = next(message for message in detail["messages"] if message["role"] == "tool")
    assert tool["tool_name"] == "run_shell"
    assert tool["ok"] is True
    assert "hi" in tool["text"]


def test_conversation_messages_missing_session(client):
    assert client.get("/api/data/conversations/no_such/messages").json()["code"] == 404


def test_emit_persist_false_does_not_store(client):
    async def go():
        await main.harness.events.emit("s_np", "test.no_persist", {"a": 1}, persist=False)
        await main.harness.events.flush()
        skipped = await main.harness.storage._fetch(
            "SELECT COUNT(*) AS c FROM events WHERE type='test.no_persist'"
        )
        await main.harness.events.emit("s_np", "test.persist", {"a": 1}, persist=True)
        await main.harness.events.flush()
        stored = await main.harness.storage._fetch(
            "SELECT COUNT(*) AS c FROM events WHERE type='test.persist'"
        )
        return skipped[0]["c"], stored[0]["c"]

    skipped, stored = asyncio.run(go())
    assert skipped == 0
    assert stored == 1


def test_prune_events_drops_old_rows_but_keeps_active(client):
    async def seed():
        async with main.harness.storage.connect() as db:
            await db.execute(
                "INSERT INTO events(session_id, run_id, type, payload, created_at) VALUES (?,?,?,?,?)",
                ("s_prune_old", "", "test.prune", "{}", "2000-01-01 00:00:00"),
            )
            await db.execute(
                "INSERT INTO events(session_id, run_id, type, payload, created_at) VALUES (?,?,?,?,?)",
                ("s_prune_new", "", "test.prune", "{}", "2999-01-01 00:00:00"),
            )
            await db.commit()

    asyncio.run(seed())
    deleted = asyncio.run(main.harness.storage.prune_events(1))
    assert deleted >= 1
    remaining = asyncio.run(
        main.harness.storage._fetch("SELECT session_id FROM events WHERE type='test.prune'")
    )
    ids = {row["session_id"] for row in remaining}
    assert "s_prune_old" not in ids
    assert "s_prune_new" in ids


def test_retry_busy_recovers_from_locked_errors(client, monkeypatch):
    monkeypatch.setattr(storage_mod, "_BUSY_BACKOFF_SEC", 0)
    calls = {"n": 0}

    async def operation():
        calls["n"] += 1
        if calls["n"] < 3:
            raise sqlite3.OperationalError("database is locked")
        return "ok"

    assert asyncio.run(main.harness.storage._retry_busy(operation)) == "ok"
    assert calls["n"] == 3


def test_retry_busy_raises_unrelated_errors(client, monkeypatch):
    monkeypatch.setattr(storage_mod, "_BUSY_BACKOFF_SEC", 0)
    calls = {"n": 0}

    async def operation():
        calls["n"] += 1
        raise sqlite3.OperationalError("no such table: missing")

    try:
        asyncio.run(main.harness.storage._retry_busy(operation))
    except sqlite3.OperationalError:
        pass
    else:
        raise AssertionError("expected OperationalError to propagate")
    assert calls["n"] == 1

