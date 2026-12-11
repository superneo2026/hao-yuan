from __future__ import annotations

from core import updater


def _clear_source_env(monkeypatch) -> None:
    for name in (
        "HAOYUAN_UPDATE_ARCHIVE_URL",
        "HAOYUAN_UPDATE_PACKAGE_URL",
        "HAOYUAN_UPDATE_GITEE",
        "HAOYUAN_UPDATE_REPO",
        "HAOYUAN_UPDATE_BRANCH",
    ):
        monkeypatch.delenv(name, raising=False)


def test_archive_urls_prefer_gitee(monkeypatch):
    _clear_source_env(monkeypatch)
    urls = updater.archive_urls()
    gitee_index = next(index for index, url in enumerate(urls) if url.startswith("https://gitee.com/"))
    github_index = next(index for index, url in enumerate(urls) if "github.com" in url)
    assert gitee_index < github_index
    assert gitee_index == 0


def test_package_urls_prefer_gitee(monkeypatch):
    _clear_source_env(monkeypatch)
    urls = updater.raw_package_urls()
    assert urls[0].startswith("https://gitee.com/")
    assert any("github" in url for url in urls[1:])


def test_fetch_ref_prefers_gitee(monkeypatch, tmp_path):
    def fake_git(root, *args, timeout=120):
        assert args[2] == "origin"
        return {"ok": True, "code": 0, "out": "", "err": ""}

    monkeypatch.setattr(updater, "_git", fake_git)
    monkeypatch.setenv("HAOYUAN_UPDATE_BRANCH", "master")
    ref, result = updater._fetch_ref(tmp_path)
    assert ref == "origin/master"
    assert result["ok"] is True


def test_fetch_ref_falls_back_to_github(monkeypatch, tmp_path):
    calls: list[tuple] = []

    def fake_git(root, *args, timeout=120):
        calls.append(args)
        if args[2] == "origin":
            return {"ok": False, "code": 1, "out": "", "err": "gitee down"}
        assert "github.com" in args[2]
        return {"ok": True, "code": 0, "out": "", "err": ""}

    monkeypatch.setattr(updater, "_git", fake_git)
    monkeypatch.setenv("HAOYUAN_UPDATE_BRANCH", "master")
    ref, result = updater._fetch_ref(tmp_path)
    assert ref == "github/master"
    assert result["ok"] is True
    assert any("github.com" in str(args) for args in calls)


def test_fetch_ref_reports_when_both_sources_fail(monkeypatch, tmp_path):
    def fake_git(root, *args, timeout=120):
        return {"ok": False, "code": 1, "out": "", "err": "unreachable"}

    monkeypatch.setattr(updater, "_git", fake_git)
    monkeypatch.setenv("HAOYUAN_UPDATE_BRANCH", "master")
    ref, result = updater._fetch_ref(tmp_path)
    assert ref == ""
    assert result["ok"] is False


def test_is_update_running_clears_stale_marker(tmp_path):
    updater._write_state(tmp_path, {"status": "running", "progress": 45, "message": "安装前端依赖"})

    assert updater.is_update_running(tmp_path) is False

    state = updater.read_state(tmp_path)
    assert state["status"] == "idle"
    assert state["progress"] == 0
    assert state["restarting"] is False


def test_is_update_running_reports_locked_worker(tmp_path):
    updater._write_state(tmp_path, {"status": "running", "progress": 45})

    assert updater.UPDATE_LOCK.acquire(blocking=False) is True
    try:
        assert updater.is_update_running(tmp_path) is True
        assert updater.read_state(tmp_path)["status"] == "running"
    finally:
        updater.UPDATE_LOCK.release()

