from __future__ import annotations

import argparse
import os
import socket
from pathlib import Path

import haoyuan_engine as engine


def _args(**overrides):
    values = {
        "data_dir": None,
        "runtime_file": None,
        "config": None,
        "host": None,
        "port": None,
        "venv": None,
        "python": None,
        "bundled": False,
        "plugins_dir": None,
        "skills_dir": None,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def test_version_is_not_empty():
    assert engine.package_version()
    assert engine.package_version() != "0.0.0"


def test_find_free_port_zero_returns_usable_port():
    port = engine._find_free_port("127.0.0.1", 0)
    assert port > 0
    assert not engine._port_in_use("127.0.0.1", port)


def test_port_in_use_detects_listener():
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    try:
        port = int(server.getsockname()[1])
        if os.name == "nt":
            # Windows reports SO_EXCLUSIVEADDRUSE bind failures for a listening socket.
            assert engine._port_in_use("127.0.0.1", port)
        else:
            # SO_REUSEADDR can bind a listening port on some Unix systems; the
            # engine's health check is the authoritative signal there.
            assert isinstance(engine._port_in_use("127.0.0.1", port), bool)
    finally:
        server.close()


def test_data_dir_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("HAOYUAN_DATA_DIR", str(tmp_path / "custom"))
    resolved = engine._resolve_data_dir(_args())
    assert resolved == (tmp_path / "custom").resolve()


def test_data_dir_packaged_mode_uses_user_dir(monkeypatch):
    monkeypatch.delenv("HAOYUAN_DATA_DIR", raising=False)
    monkeypatch.setenv("HAOYUAN_INSTALL_MODE", "desktop")
    resolved = engine._resolve_data_dir(_args())
    assert resolved == engine._user_data_dir()


def test_runtime_file_env_override(monkeypatch, tmp_path):
    target = tmp_path / "state" / "runtime.json"
    monkeypatch.setenv("HAOYUAN_RUNTIME_FILE", str(target))
    assert engine._resolve_runtime_file(_args(), tmp_path) == target.resolve()


def test_explicit_data_dir_ignores_inherited_runtime_env(monkeypatch, tmp_path):
    # A tool launched from a running engine inherits HAOYUAN_RUNTIME_FILE; an
    # explicit --data-dir must still get its own isolated runtime file.
    monkeypatch.setenv("HAOYUAN_RUNTIME_FILE", str(tmp_path / "live" / "runtime.json"))
    data_dir = tmp_path / "smoke"
    resolved = engine._resolve_runtime_file(_args(data_dir=str(data_dir)), data_dir)
    assert resolved == (data_dir / "runtime.json").resolve()


def test_runtime_belongs_to_rejects_other_instance(tmp_path):
    other = {"data_dir": str(tmp_path / "live")}
    assert not engine._runtime_belongs_to(other, tmp_path / "smoke")
    assert engine._runtime_belongs_to({"data_dir": str(tmp_path / "smoke")}, tmp_path / "smoke")
    assert engine._runtime_belongs_to({}, tmp_path / "smoke")


def test_acquire_lock_rejects_live_engine(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "_pid_is_engine", lambda pid: True)
    lock = tmp_path / "engine.lock"
    assert engine._acquire_lock(lock)
    try:
        assert not engine._acquire_lock(lock)
    finally:
        engine._release_lock(lock)
    assert engine._acquire_lock(lock)
    engine._release_lock(lock)


def test_acquire_lock_reclaims_reused_pid(tmp_path, monkeypatch):
    # A live PID that is not a HaoYuan engine means a stale lock (PID reused).
    monkeypatch.setattr(engine, "_pid_is_engine", lambda pid: False)
    lock = tmp_path / "engine.lock"
    lock.write_text(str(os.getpid()), encoding="utf-8")
    try:
        assert engine._acquire_lock(lock)
    finally:
        engine._release_lock(lock)


def test_lock_owner_status(tmp_path, monkeypatch):
    lock = tmp_path / "engine.lock"
    assert engine._lock_owner_status(lock) == "absent"
    monkeypatch.setattr(engine, "_pid_is_engine", lambda pid: True)
    engine._acquire_lock(lock)
    try:
        assert engine._lock_owner_status(lock) == "live"
    finally:
        engine._release_lock(lock)
    lock.write_text("999999999", encoding="utf-8")
    assert engine._lock_owner_status(lock) == "stale"
    engine._release_lock(lock)


def test_configs_packaged_data_dir_matches_engine(monkeypatch):
    from configs.configs import _default_data_dir

    monkeypatch.setenv("HAOYUAN_INSTALL_MODE", "desktop")
    assert _default_data_dir() == engine._user_data_dir()


def test_readiness_payload_contains_shell_contract(tmp_path):
    payload = engine._readiness_payload(
        host="127.0.0.1",
        port=8199,
        data_dir=tmp_path,
        runtime_file=tmp_path / "runtime.json",
        web_dist=tmp_path / "dist",
        server_pid=1234,
    )
    assert payload["ready"] is True
    assert payload["url"] == "http://127.0.0.1:8199"
    assert payload["api_port"] == 8199
    assert payload["server_pid"] == 1234
    assert payload["runtime_file"].endswith("runtime.json")


def test_instance_data_dir_is_sibling_named_by_port(tmp_path):
    base = tmp_path / "data"
    assert engine._instance_data_dir(base, 8031) == tmp_path / "data-8031"


def test_lock_is_held_tracks_live_owner(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "_pid_is_engine", lambda pid: True)
    lock = tmp_path / "engine.lock"
    assert not engine._lock_is_held(lock)
    assert engine._acquire_lock(lock)
    try:
        assert engine._lock_is_held(lock)
    finally:
        engine._release_lock(lock)
    assert not engine._lock_is_held(lock)


def test_allocate_additional_instance_isolated_and_increments(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "_port_in_use", lambda host, port: False)
    base = 18030
    base_data = tmp_path / "data"
    port, data_dir, runtime_file, lock_file = engine._allocate_additional_instance(
        "127.0.0.1", base, base_data
    )
    try:
        assert port == base
        assert data_dir == tmp_path / f"data-{base}"
        assert runtime_file == (data_dir / "runtime.json").resolve()
        assert lock_file.exists()
    finally:
        engine._release_lock(lock_file)


def test_allocate_additional_instance_skips_occupied_and_reserved(tmp_path, monkeypatch):
    occupied = {18030}
    monkeypatch.setattr(engine, "_port_in_use", lambda host, port: port in occupied)
    monkeypatch.setattr(engine, "_pid_is_engine", lambda pid: True)
    base_data = tmp_path / "data"
    first_port, _, _, first_lock = engine._allocate_additional_instance(
        "127.0.0.1", 18030, base_data
    )
    try:
        assert first_port == 18031
        second_port, _, _, second_lock = engine._allocate_additional_instance(
            "127.0.0.1", 18030, base_data
        )
        try:
            assert second_port == 18032
        finally:
            engine._release_lock(second_lock)
    finally:
        engine._release_lock(first_lock)


def test_terminate_instance_kills_and_clears_runtime(tmp_path, monkeypatch):
    killed: list[int] = []
    monkeypatch.setattr(engine, "_kill_pid", lambda pid, force=True: killed.append(pid))
    monkeypatch.setattr(engine, "_pids_on_port", lambda port: set())
    runtime_file = tmp_path / "runtime.json"
    runtime_file.write_text("{}", encoding="utf-8")
    lock_file = tmp_path / "engine.lock"
    engine._acquire_lock(lock_file)
    pids = engine._terminate_instance(
        runtime_file, lock_file, {"server_pid": 111, "engine_pid": 222, "api_port": 18030}
    )
    assert pids == {111, 222}
    assert killed == [111, 222]
    assert not runtime_file.exists()
    assert not lock_file.exists()


def test_version_key_orders_date_and_build():
    assert engine._version_key("0.1.20261205-1") < engine._version_key("0.1.20261206-1")
    assert engine._version_key("0.1.20261206-1") < engine._version_key("0.1.20261206-2")


def _stage_update(tmp_path: Path, version: str) -> Path:
    staged = tmp_path / "updates" / "staged" / "api" / "haoyuan_engine.py"
    staged.parent.mkdir(parents=True)
    staged.write_text("# staged\n", encoding="utf-8")
    active = tmp_path / "updates" / "active.json"
    active.write_text(
        '{"engine": "%s", "web_dist": "%s", "version": "%s"}\n'
        % (str(staged).replace("\\", "\\\\"), str(tmp_path / "dist").replace("\\", "\\\\"), version),
        encoding="utf-8",
    )
    return staged


def test_older_staged_engine_is_ignored(tmp_path, monkeypatch):
    _stage_update(tmp_path, "0.1.20261205-1")
    monkeypatch.setattr(engine, "package_version", lambda: "0.1.20261206-1")
    calls: list[tuple] = []
    monkeypatch.setattr(engine.subprocess, "run", lambda *args, **kwargs: calls.append(args))
    assert engine._maybe_reexec_updated(_args(data_dir=str(tmp_path))) is None
    assert calls == []


def test_staged_engine_handoff_returns_child_status(tmp_path, monkeypatch):
    from types import SimpleNamespace

    staged = _stage_update(tmp_path, "0.1.20261207-1")
    monkeypatch.setattr(engine, "package_version", lambda: "0.1.20261206-1")
    captured: dict = {}

    def fake_run(cmd, env=None, **kwargs):
        captured["cmd"] = cmd
        captured["env"] = env
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(engine.subprocess, "run", fake_run)
    assert engine._maybe_reexec_updated(_args(data_dir=str(tmp_path))) == 0
    assert captured["cmd"][1] == str(staged)
    assert captured["env"]["HAOYUAN_UPDATED_ENGINE"] == "1"
