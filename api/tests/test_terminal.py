from __future__ import annotations

import os
import select
import time

import pytest

from extensions import terminal as term


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _read_until(ws, marker: str, max_frames: int = 160) -> str:
    seen = ""
    for _ in range(max_frames):
        message = ws.receive_json()
        if message.get("type") == "output":
            seen += message.get("data", "")
        if marker in seen:
            return seen
    raise AssertionError(f"terminal output never contained {marker!r}: {seen[-400:]!r}")


def _wait_dead(pid: int, timeout: float = 4.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not _alive(pid):
            return True
        time.sleep(0.1)
    return not _alive(pid)


@pytest.mark.skipif(not term._POSIX, reason="PTY terminal is POSIX only")
def test_resolve_cwd_falls_back_to_home(tmp_path):
    assert term._resolve_cwd(str(tmp_path)) == os.path.realpath(str(tmp_path))
    assert term._resolve_cwd("/definitely/not/a/real/path") == os.path.expanduser("~")


@pytest.mark.skipif(not term._POSIX, reason="PTY terminal is POSIX only")
def test_spawn_shell_roundtrip(tmp_path):
    master, process, shell = term.spawn_terminal(str(tmp_path), rows=30, cols=100)
    try:
        assert process.poll() is None
        assert shell
        os.write(master, b"echo HAOYUAN-TERM-OK\n")
        buffer = b""
        deadline = time.time() + 8
        while time.time() < deadline and b"HAOYUAN-TERM-OK" not in buffer:
            ready, _, _ = select.select([master], [], [], 0.2)
            if ready:
                buffer += os.read(master, 65536)
        assert b"HAOYUAN-TERM-OK" in buffer
        term._set_winsize(master, 40, 120)
    finally:
        term.terminate_terminal(master, process)
    assert process.poll() is not None


@pytest.mark.skipif(not term._POSIX, reason="PTY terminal is POSIX only")
def test_terminal_websocket_roundtrip(client, tmp_path):
    with client.websocket_connect(f"/ws/terminal?cwd={tmp_path}&cols=80&rows=24") as ws:
        ready = ws.receive_json()
        assert ready["type"] == "ready"
        assert ready["cwd"] == os.path.realpath(str(tmp_path))
        assert ready["session_id"].startswith("t_")
        ws.send_json({"type": "input", "data": "echo HAOYUAN-WS-OK\n"})
        assert "HAOYUAN-WS-OK" in _read_until(ws, "HAOYUAN-WS-OK")
        session_id = ready["session_id"]
    client.delete(f"/api/terminal/sessions/{session_id}")


@pytest.mark.skipif(not term._POSIX, reason="PTY terminal is POSIX only")
def test_terminal_session_survives_detach_and_replays(client, tmp_path):
    with client.websocket_connect(f"/ws/terminal?cwd={tmp_path}&cols=90&rows=28") as ws:
        ready = ws.receive_json()
        session_id = ready["session_id"]
        pid = ready["pid"]
        ws.send_json({"type": "input", "data": "echo PERSIST-ONE\n"})
        _read_until(ws, "PERSIST-ONE")

    assert _alive(pid), "detached terminal should keep its shell alive"
    listing = client.get("/api/terminal/sessions").json()["data"]["sessions"]
    entry = next((item for item in listing if item["id"] == session_id), None)
    assert entry is not None
    assert entry["attached"] == 0
    assert entry["ended"] is False

    with client.websocket_connect(f"/ws/terminal?session_id={session_id}&last_seq=0&cols=90&rows=28") as ws:
        resumed = ws.receive_json()
        assert resumed["session_id"] == session_id
        assert resumed["pid"] == pid
        replay = _read_until(ws, "PERSIST-ONE")
        assert "PERSIST-ONE" in replay
        ws.send_json({"type": "input", "data": "echo PERSIST-TWO\n"})
        assert "PERSIST-TWO" in _read_until(ws, "PERSIST-TWO")

    assert client.delete(f"/api/terminal/sessions/{session_id}").json()["code"] == 200
    assert _wait_dead(pid), "explicit close should terminate the shell"


@pytest.mark.skipif(not term._POSIX, reason="PTY terminal is POSIX only")
def test_terminal_close_message_terminates(client, tmp_path):
    with client.websocket_connect(f"/ws/terminal?cwd={tmp_path}&cols=80&rows=24") as ws:
        ready = ws.receive_json()
        session_id = ready["session_id"]
        pid = ready["pid"]
        ws.send_json({"type": "close"})
        message = ws.receive_json()
        assert message["type"] == "exit"
    assert _wait_dead(pid)
    assert client.delete(f"/api/terminal/sessions/{session_id}").json()["code"] == 404


@pytest.mark.skipif(not term._POSIX, reason="PTY terminal is POSIX only")
def test_terminal_stale_session_id_creates_new(client, tmp_path):
    with client.websocket_connect(f"/ws/terminal?cwd={tmp_path}&session_id=t_deadbeef&cols=80&rows=24") as ws:
        ready = ws.receive_json()
        assert ready["type"] == "ready"
        assert ready["session_id"] != "t_deadbeef"
        session_id = ready["session_id"]
    client.delete(f"/api/terminal/sessions/{session_id}")
