from __future__ import annotations

import threading
import zipfile
from pathlib import Path

from core import updater


def _git_info(root: Path, version: str = "0.1.20261211-1") -> dict:
    return {
        "root": str(root),
        "client": "web",
        "install_mode": "source",
        "source": "git",
        "version": version,
        "commit": "old-commit",
        "dirty": False,
        "branch": "master",
        "repo": "neo163/hao-yuan",
        "repo_url": "https://gitee.com/neo163/hao-yuan.git",
    }


def test_apply_update_git_source_completes(tmp_path, monkeypatch):
    root = tmp_path / "root"
    (root / "api").mkdir(parents=True)
    (root / "web" / "dist").mkdir(parents=True)
    (root / "package.json").write_text('{"version": "0.1.20261211-1"}', encoding="utf-8")

    restarted: dict = {}
    monkeypatch.setattr(updater, "current_root", lambda: root)
    monkeypatch.setattr(updater, "_runtime_info", lambda _root: _git_info(root))
    monkeypatch.setattr(
        updater,
        "check_update",
        lambda fetch=True, data_dir=None: {
            "available": True,
            "latest": {"version": "0.1.20261212-1", "commit": "new-commit"},
        },
    )
    monkeypatch.setattr(updater, "_fetch_ref", lambda _root: ("origin/master", {"ok": True}))
    monkeypatch.setattr(
        updater,
        "_git",
        lambda _root, *args, timeout=120: {"ok": True, "code": 0, "out": "", "err": ""},
    )
    monkeypatch.setattr(updater, "_pip_install", lambda *args, **kwargs: None)
    monkeypatch.setattr(updater, "_npm_build", lambda *args, **kwargs: None)
    monkeypatch.setattr(updater, "_load_version", lambda _root: "0.1.20261212-1")
    monkeypatch.setattr(updater, "_local_commit", lambda _root: "new-commit")
    monkeypatch.setattr(
        updater,
        "_restart",
        lambda data_dir, engine, web_dist: restarted.update(engine=str(engine), web=str(web_dist)),
    )

    state = updater.apply_update(tmp_path)

    assert state["status"] == "done"
    assert state["version"] == "0.1.20261212-1"
    assert restarted["engine"] == str(root / "api" / "haoyuan_engine.py")
    assert restarted["web"] == str(root / "web" / "dist")


def test_apply_update_archive_source_completes(tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()

    archive = tmp_path / "hao-yuan-master.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("hao-yuan-master/api/haoyuan_engine.py", "print('ok')\n")
        bundle.writestr("hao-yuan-master/package.json", '{"version": "0.1.20261212-2"}')
        bundle.writestr("hao-yuan-master/web/dist/index.html", "<!doctype html>")

    info = {
        "root": str(root),
        "client": "desktop",
        "install_mode": "desktop",
        "source": "archive",
        "version": "0.1.20261211-1",
        "commit": "",
        "dirty": False,
        "branch": "master",
        "repo": "neo163/hao-yuan",
        "repo_url": "https://gitee.com/neo163/hao-yuan.git",
    }
    restarted: dict = {}
    monkeypatch.setattr(updater, "current_root", lambda: root)
    monkeypatch.setattr(updater, "_runtime_info", lambda _root: info)
    monkeypatch.setattr(
        updater,
        "check_update",
        lambda fetch=True, data_dir=None: {
            "available": True,
            "latest": {"version": "0.1.20261212-2", "commit": "new-commit"},
        },
    )
    monkeypatch.setattr(updater, "_download_archive_sources", lambda _data_dir: archive)
    monkeypatch.setattr(updater, "_pip_install", lambda *args, **kwargs: None)
    monkeypatch.setattr(updater, "_npm_build", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        updater,
        "_restart",
        lambda data_dir, engine, web_dist: restarted.update(engine=str(engine), web=str(web_dist)),
    )

    state = updater.apply_update(tmp_path)

    assert state["status"] == "done"
    assert state["version"] == "0.1.20261212-2"
    active = tmp_path / "updates" / "active.json"
    assert active.is_file()
    assert restarted["engine"].endswith("api\\haoyuan_engine.py") or restarted["engine"].endswith(
        "api/haoyuan_engine.py"
    )


def test_stale_running_state_does_not_block_apply(client, monkeypatch):
    from configs.configs import DATA_DIR

    updater._write_state(DATA_DIR, {"status": "running", "progress": 45, "message": "安装前端依赖"})

    started = threading.Event()
    captured: dict = {}

    def fake_apply(data_dir, force=False):
        captured["force"] = force
        started.set()

    monkeypatch.setattr(updater, "apply_update", fake_apply)

    response = client.post("/api/update/apply", json={"confirm": True, "force": True})
    body = response.json()

    assert body["code"] == 200, body
    assert body["data"]["started"] is True
    assert body["data"]["force"] is True
    assert started.wait(2.0) is True
    assert captured["force"] is True
    assert updater.read_state(DATA_DIR).get("status") != "running"


def test_apply_update_aborts_on_dirty_without_force(tmp_path, monkeypatch):
    root = tmp_path / "root"
    (root / "api").mkdir(parents=True)
    (root / "web" / "dist").mkdir(parents=True)
    (root / "package.json").write_text('{"version": "0.1.20261211-1"}', encoding="utf-8")

    info = _git_info(root)
    info["dirty"] = True
    fetched = {"called": False}
    monkeypatch.setattr(updater, "current_root", lambda: root)
    monkeypatch.setattr(updater, "_runtime_info", lambda _root: info)
    monkeypatch.setattr(
        updater,
        "check_update",
        lambda fetch=True, data_dir=None: {
            "available": True,
            "latest": {"version": "0.1.20261212-1", "commit": "new-commit"},
        },
    )

    def fake_fetch(_root):
        fetched["called"] = True
        return "origin/master", {"ok": True}

    monkeypatch.setattr(updater, "_fetch_ref", fake_fetch)

    state = updater.apply_update(tmp_path)

    assert state["status"] == "error"
    assert "未提交修改" in (state.get("error") or "")
    assert fetched["called"] is False


def test_apply_update_force_overwrites_dirty_tree(tmp_path, monkeypatch):
    root = tmp_path / "root"
    (root / "api").mkdir(parents=True)
    (root / "web" / "dist").mkdir(parents=True)
    (root / "package.json").write_text('{"version": "0.1.20261211-1"}', encoding="utf-8")

    info = _git_info(root)
    info["dirty"] = True
    git_calls: list[tuple] = []

    def fake_git(_root, *args, timeout=120):
        git_calls.append(args)
        return {"ok": True, "code": 0, "out": "", "err": ""}

    monkeypatch.setattr(updater, "current_root", lambda: root)
    monkeypatch.setattr(updater, "_runtime_info", lambda _root: info)
    monkeypatch.setattr(
        updater,
        "check_update",
        lambda fetch=True, data_dir=None: {
            "available": True,
            "latest": {"version": "0.1.20261212-1", "commit": "new-commit"},
        },
    )
    monkeypatch.setattr(updater, "_fetch_ref", lambda _root: ("origin/master", {"ok": True}))
    monkeypatch.setattr(updater, "_git", fake_git)
    monkeypatch.setattr(updater, "_pip_install", lambda *args, **kwargs: None)
    monkeypatch.setattr(updater, "_npm_build", lambda *args, **kwargs: None)
    monkeypatch.setattr(updater, "_load_version", lambda _root: "0.1.20261212-1")
    monkeypatch.setattr(updater, "_local_commit", lambda _root: "new-commit")
    monkeypatch.setattr(updater, "_restart", lambda *args, **kwargs: None)

    state = updater.apply_update(tmp_path, force=True)

    assert state["status"] == "done"
    assert ("reset", "--hard", "origin/master") in git_calls
    assert not any(args[:1] == ("merge",) for args in git_calls)



def test_applied_marker_roundtrip(tmp_path):
    assert updater.read_applied(tmp_path) == {}

    updater._write_applied(tmp_path, "0.1.20261212-1", "abc123")
    marker = updater.read_applied(tmp_path)
    assert marker["version"] == "0.1.20261212-1"
    assert marker["commit"] == "abc123"

    updater.clear_applied(tmp_path)
    assert updater.read_applied(tmp_path) == {}


def test_pending_marker_keeps_update_available(tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    (root / "package.json").write_text('{"version": "0.1.20261211-1"}', encoding="utf-8")

    info = {
        "root": str(root),
        "client": "web",
        "install_mode": "source",
        "source": "git",
        "version": "0.1.20261211-1",
        "commit": "abc123",
        "dirty": False,
        "branch": "master",
        "repo": "neo163/hao-yuan",
        "repo_url": "https://gitee.com/neo163/hao-yuan.git",
    }
    monkeypatch.setattr(updater, "current_root", lambda: root)
    monkeypatch.setattr(updater, "_runtime_info", lambda _root: info)
    monkeypatch.setattr(updater, "_local_commit_rev", lambda _root, _ref: "abc123")
    monkeypatch.setattr(updater, "_remote_version_git", lambda _root, _ref="": "0.1.20261211-1")

    updater._write_applied(tmp_path, "0.1.20261211-1", "abc123")

    result = updater.check_update(fetch=False, data_dir=tmp_path)

    assert result["available"] is True
    assert result["pending_restart"] is True
    assert result["reason"] == "更新已就绪，等待重启生效"


def test_apply_update_resumes_after_merged_code(tmp_path, monkeypatch):
    root = tmp_path / "root"
    (root / "api").mkdir(parents=True)
    (root / "web" / "dist").mkdir(parents=True)
    (root / "package.json").write_text('{"version": "0.1.20261212-1"}', encoding="utf-8")

    fetched = {"called": False}
    restarted = {"called": False}
    monkeypatch.setattr(updater, "current_root", lambda: root)
    monkeypatch.setattr(updater, "_runtime_info", lambda _root: _git_info(root, "0.1.20261212-1"))
    monkeypatch.setattr(
        updater,
        "check_update",
        lambda fetch=True, data_dir=None: {
            "available": True,
            "pending_restart": True,
            "latest": {"version": "0.1.20261212-1", "commit": "new-commit"},
        },
    )

    def fake_fetch(_root):
        fetched["called"] = True
        return "origin/master", {"ok": True}

    monkeypatch.setattr(updater, "_fetch_ref", fake_fetch)
    monkeypatch.setattr(
        updater,
        "_git",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("git merge must be skipped")),
    )
    monkeypatch.setattr(updater, "_local_commit", lambda _root: "new-commit")
    monkeypatch.setattr(updater, "_load_version", lambda _root: "0.1.20261212-1")
    monkeypatch.setattr(updater, "_pip_install", lambda *args, **kwargs: None)
    monkeypatch.setattr(updater, "_npm_build", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        updater, "_restart", lambda *args, **kwargs: restarted.update(called=True)
    )
    updater._write_applied(tmp_path, "0.1.20261212-1", "new-commit")

    state = updater.apply_update(tmp_path)

    assert state["status"] == "done"
    assert fetched["called"] is False
    assert restarted["called"] is True


def test_apply_update_resume_built_marker_skips_build(tmp_path, monkeypatch):
    root = tmp_path / "root"
    (root / "api").mkdir(parents=True)
    (root / "web" / "dist").mkdir(parents=True)
    (root / "package.json").write_text('{"version": "0.1.20261212-1"}', encoding="utf-8")

    restarted = {"called": False}
    monkeypatch.setattr(updater, "current_root", lambda: root)
    monkeypatch.setattr(updater, "_runtime_info", lambda _root: _git_info(root, "0.1.20261212-1"))
    monkeypatch.setattr(
        updater,
        "check_update",
        lambda fetch=True, data_dir=None: {
            "available": True,
            "pending_restart": True,
            "latest": {"version": "0.1.20261212-1", "commit": "new-commit"},
        },
    )
    monkeypatch.setattr(
        updater,
        "_git",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("git must be skipped")),
    )
    monkeypatch.setattr(
        updater,
        "_pip_install",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("pip must be skipped")),
    )
    monkeypatch.setattr(
        updater,
        "_npm_build",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("npm build must be skipped")),
    )
    monkeypatch.setattr(updater, "_local_commit", lambda _root: "new-commit")
    monkeypatch.setattr(updater, "_load_version", lambda _root: "0.1.20261212-1")
    monkeypatch.setattr(updater, "_restart", lambda *args, **kwargs: restarted.update(called=True))
    updater._write_applied(tmp_path, "0.1.20261212-1", "new-commit", built=True)

    state = updater.apply_update(tmp_path)

    assert state["status"] == "done"
    assert restarted["called"] is True
    assert updater.read_applied(tmp_path).get("built") is True


def test_restart_service_only_spawns_restart(tmp_path, monkeypatch):
    root = tmp_path / "root"
    (root / "api").mkdir(parents=True)
    (root / "web" / "dist").mkdir(parents=True)
    (root / "api" / "haoyuan_engine.py").write_text("print('ok')\n", encoding="utf-8")
    restarted = {}
    monkeypatch.setattr(updater, "current_root", lambda: root)
    monkeypatch.setattr(
        updater,
        "_restart",
        lambda data_dir, engine, web_dist: restarted.update(engine=str(engine), web=str(web_dist)),
    )

    state = updater.restart_service(tmp_path)

    assert state["status"] == "done"
    assert state["restarting"] is True
    assert restarted["engine"] == str(root / "api" / "haoyuan_engine.py")
    assert restarted["web"] == str(root / "web" / "dist")


def test_no_marker_and_same_version_is_not_available(tmp_path, monkeypatch):
    root = tmp_path / "root"
    root.mkdir()
    (root / "package.json").write_text('{"version": "0.1.20261211-1"}', encoding="utf-8")

    info = {
        "root": str(root),
        "client": "web",
        "install_mode": "source",
        "source": "git",
        "version": "0.1.20261211-1",
        "commit": "abc123",
        "dirty": False,
        "branch": "master",
        "repo": "neo163/hao-yuan",
        "repo_url": "https://gitee.com/neo163/hao-yuan.git",
    }
    monkeypatch.setattr(updater, "current_root", lambda: root)
    monkeypatch.setattr(updater, "_runtime_info", lambda _root: info)
    monkeypatch.setattr(updater, "_local_commit_rev", lambda _root, _ref: "abc123")
    monkeypatch.setattr(updater, "_remote_version_git", lambda _root, _ref="": "0.1.20261211-1")

    result = updater.check_update(fetch=False, data_dir=tmp_path)

    assert result["available"] is False
    assert result["pending_restart"] is False

