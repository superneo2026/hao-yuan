from __future__ import annotations

import os
import time

import pytest


def _workspace(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir(parents=True, exist_ok=True)
    return workspace


def _read(client, workspace, path):
    return client.get("/api/workspace/file", params={"workspace": str(workspace), "path": path}).json()


def test_editor_save_and_conflict(client, tmp_path):
    workspace = _workspace(tmp_path)
    target = workspace / "a.py"
    target.write_text("print(1)\n", encoding="utf-8")

    opened = _read(client, workspace, "a.py")
    assert opened["code"] == 200
    assert opened["data"]["content"] == "print(1)\n"
    assert opened["data"]["editable"] is True
    assert opened["data"]["eol"] == "\n"
    base_mtime = opened["data"]["mtime"]

    saved = client.put(
        "/api/workspace/file",
        json={
            "workspace": str(workspace),
            "path": "a.py",
            "content": "print(2)\n",
            "base_mtime": base_mtime,
            "eol": "\n",
        },
    ).json()
    assert saved["code"] == 200
    assert target.read_text(encoding="utf-8") == "print(2)\n"

    time.sleep(0.05)
    target.write_text("print(3)\n", encoding="utf-8")
    os.utime(target, (time.time() + 5, time.time() + 5))

    conflict = client.put(
        "/api/workspace/file",
        json={
            "workspace": str(workspace),
            "path": "a.py",
            "content": "print(4)\n",
            "base_mtime": base_mtime,
            "eol": "\n",
        },
    ).json()
    assert conflict["code"] == 409
    assert target.read_text(encoding="utf-8") == "print(3)\n"

    forced = client.put(
        "/api/workspace/file",
        json={
            "workspace": str(workspace),
            "path": "a.py",
            "content": "print(4)\n",
            "base_mtime": base_mtime,
            "eol": "\n",
            "force": True,
        },
    ).json()
    assert forced["code"] == 200
    assert target.read_text(encoding="utf-8") == "print(4)\n"


def test_editor_preserves_crlf(client, tmp_path):
    workspace = _workspace(tmp_path)
    target = workspace / "b.txt"
    target.write_bytes(b"one\r\ntwo\r\n")

    opened = _read(client, workspace, "b.txt")
    assert opened["code"] == 200
    assert opened["data"]["content"] == "one\ntwo\n"
    assert opened["data"]["eol"] == "\r\n"
    assert opened["data"]["editable"] is True

    saved = client.put(
        "/api/workspace/file",
        json={
            "workspace": str(workspace),
            "path": "b.txt",
            "content": "one\nTWO\n",
            "base_mtime": opened["data"]["mtime"],
            "eol": "\r\n",
        },
    ).json()
    assert saved["code"] == 200
    assert target.read_bytes() == b"one\r\nTWO\r\n"


def test_editor_non_utf8_is_read_only(client, tmp_path):
    workspace = _workspace(tmp_path)
    (workspace / "legacy.txt").write_bytes(b"\xff\xfehello")

    opened = _read(client, workspace, "legacy.txt")
    assert opened["code"] == 200
    assert opened["data"]["editable"] is False
    assert opened["data"]["encoding"] == "non-utf8"


def test_editor_create_move_delete(client, tmp_path):
    workspace = _workspace(tmp_path)

    created = client.post(
        "/api/workspace/create",
        json={"workspace": str(workspace), "path": "src/new.py", "kind": "file", "content": "x = 1\n"},
    ).json()
    assert created["code"] == 200
    assert (workspace / "src" / "new.py").read_text(encoding="utf-8") == "x = 1\n"

    duplicate = client.post(
        "/api/workspace/create",
        json={"workspace": str(workspace), "path": "src/new.py", "kind": "file"},
    ).json()
    assert duplicate["code"] == 409

    folder = client.post(
        "/api/workspace/create",
        json={"workspace": str(workspace), "path": "docs", "kind": "dir"},
    ).json()
    assert folder["code"] == 200
    assert (workspace / "docs").is_dir()

    moved = client.post(
        "/api/workspace/move",
        json={"workspace": str(workspace), "src": "src/new.py", "dst": "src/renamed.py"},
    ).json()
    assert moved["code"] == 200
    assert not (workspace / "src" / "new.py").exists()
    assert (workspace / "src" / "renamed.py").is_file()

    deleted = client.delete(
        "/api/workspace/path",
        params={"workspace": str(workspace), "path": "src/renamed.py"},
    ).json()
    assert deleted["code"] == 200
    assert not (workspace / "src" / "renamed.py").exists()

    removed_dir = client.delete(
        "/api/workspace/path",
        params={"workspace": str(workspace), "path": "docs", "recursive": "true"},
    ).json()
    assert removed_dir["code"] == 200
    assert not (workspace / "docs").exists()


@pytest.mark.skipif(os.name == "nt", reason="symlink test is POSIX only")
def test_workspace_tree_keeps_symlink_names_and_top_level(client, tmp_path):
    workspace = _workspace(tmp_path)
    (workspace / "real").mkdir()
    (workspace / "real" / "f.txt").write_text("x", encoding="utf-8")
    (workspace / "z.txt").write_text("z", encoding="utf-8")
    os.symlink("real", workspace / "link")

    items = client.get(
        "/api/workspace/tree", params={"workspace": str(workspace), "max_entries": 50}
    ).json()["data"]["items"]
    paths = {item["path"] for item in items}
    assert "link" in paths
    assert "real/f.txt" in paths
    assert not any(path.startswith("link/") for path in paths)

    limited = client.get(
        "/api/workspace/tree", params={"workspace": str(workspace), "max_entries": 3}
    ).json()["data"]["items"]
    limited_paths = [item["path"] for item in limited]
    assert "link" in limited_paths
    assert "real" in limited_paths
    assert "z.txt" in limited_paths


def test_editor_blocks_path_escape(client, tmp_path):
    workspace = _workspace(tmp_path)
    outside = tmp_path / "evil.txt"

    saved = client.put(
        "/api/workspace/file",
        json={"workspace": str(workspace), "path": "../evil.txt", "content": "nope\n"},
    ).json()
    assert saved["code"] != 200
    assert not outside.exists()

    deleted = client.delete(
        "/api/workspace/path",
        params={"workspace": str(workspace), "path": "..", "recursive": "true"},
    ).json()
    assert deleted["code"] != 200
    assert workspace.is_dir()
