from __future__ import annotations

from datetime import datetime

from core import update_reminder, updater


def _check_result(available: bool, version: str = "0.2.0", commit: str = "remote-commit") -> dict:
    return {
        "available": available,
        "reason": "发现新版本" if available else "当前已是最新版本",
        "pending_restart": False,
        "current": {
            "version": "0.1.0",
            "commit": "local-commit",
            "dirty": False,
        },
        "latest": {
            "version": version,
            "commit": commit,
        },
    }


def test_next_check_time_is_monday_noon():
    monday_morning = datetime(2026, 12, 21, 9, 30)
    assert update_reminder.next_check_time(monday_morning) == datetime(2026, 12, 21, 12, 0)
    monday_afternoon = datetime(2026, 12, 21, 12, 1)
    assert update_reminder.next_check_time(monday_afternoon) == datetime(2026, 12, 28, 12, 0)
    sunday = datetime(2026, 12, 20, 23, 0)
    assert update_reminder.next_check_time(sunday) == datetime(2026, 12, 21, 12, 0)
    tuesday = datetime(2026, 12, 22, 8, 0)
    assert update_reminder.next_check_time(tuesday) == datetime(2026, 12, 28, 12, 0)


def test_scheduled_check_arms_reminder_and_dismiss_sticks_until_next_week(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "check_update", lambda fetch=True, data_dir=None: _check_result(True))
    state = update_reminder.run_scheduled_check(tmp_path)
    assert state["available"] is True
    assert state["ask"] is True
    assert state["should_prompt"] is True
    assert state["version"] == "0.2.0"
    assert state["checked_week"] == update_reminder.week_key()

    dismissed = update_reminder.dismiss_reminder(tmp_path)
    assert dismissed["ask"] is False
    assert dismissed["dismissed_version"] == "0.2.0"
    assert update_reminder.read_reminder(tmp_path)["should_prompt"] is False

    # Next weekly check with an update still present re-enters the prompt mechanism.
    monkeypatch.setattr(updater, "check_update", lambda fetch=True, data_dir=None: _check_result(True))
    again = update_reminder.run_scheduled_check(tmp_path)
    assert again["ask"] is True
    assert again["dismissed_version"] == ""
    assert again["should_prompt"] is True


def test_scheduled_check_clears_reminder_when_no_update(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "check_update", lambda fetch=True, data_dir=None: _check_result(True))
    update_reminder.run_scheduled_check(tmp_path)
    monkeypatch.setattr(updater, "check_update", lambda fetch=True, data_dir=None: _check_result(False))
    state = update_reminder.run_scheduled_check(tmp_path)
    assert state["available"] is False
    assert state["ask"] is False
    assert state["should_prompt"] is False


def test_network_failure_keeps_existing_reminder(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "check_update", lambda fetch=True, data_dir=None: _check_result(True))
    update_reminder.run_scheduled_check(tmp_path)
    failed = {
        "available": False,
        "reason": "无法连接 Gitee 更新源",
        "pending_restart": False,
        "current": {"version": "0.1.0", "commit": "local-commit", "dirty": False},
        "latest": {"version": "", "commit": ""},
    }
    monkeypatch.setattr(updater, "check_update", lambda fetch=True, data_dir=None: failed)
    state = update_reminder.run_scheduled_check(tmp_path)
    assert state["available"] is True
    assert state["ask"] is True
    assert state["version"] == "0.2.0"


def test_resolve_after_boot_clears_applied_reminder(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "check_update", lambda fetch=True, data_dir=None: _check_result(True))
    update_reminder.run_scheduled_check(tmp_path)
    monkeypatch.setattr(
        updater,
        "_runtime_info",
        lambda _root: {"version": "0.2.0", "commit": "remote-commit", "dirty": False},
    )
    state = update_reminder.resolve_after_boot(tmp_path)
    assert state["available"] is False
    assert state["ask"] is False
    stored = update_reminder.read_reminder(tmp_path)
    assert stored["should_prompt"] is False


def test_resolve_after_boot_keeps_unapplied_reminder(tmp_path, monkeypatch):
    monkeypatch.setattr(updater, "check_update", lambda fetch=True, data_dir=None: _check_result(True))
    update_reminder.run_scheduled_check(tmp_path)
    monkeypatch.setattr(
        updater,
        "_runtime_info",
        lambda _root: {"version": "0.1.0", "commit": "local-commit", "dirty": False},
    )
    state = update_reminder.resolve_after_boot(tmp_path)
    assert state["available"] is True
    assert state["ask"] is True
    assert state["should_prompt"] is True
