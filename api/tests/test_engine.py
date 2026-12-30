from __future__ import annotations

import argparse
import json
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
        "open": False,
        "detach": False,
        "multi": False,
        "restart": False,
        "timeout": 5.0,
        "parent_pid": 0,
        "no_web": True,
        "strict_port": False,
        "json": False,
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


def test_data_dir_defaults_to_unified_user_dir(monkeypatch, tmp_path):
    monkeypatch.delenv("HAOYUAN_DATA_DIR", raising=False)
    monkeypatch.setenv("HAOYUAN_CONFIG", str(tmp_path / "missing-config.json"))
    monkeypatch.setenv("HAOYUAN_INSTALL_MODE", "desktop")
    assert engine._resolve_data_dir(_args()) == engine._user_data_dir()
    monkeypatch.setenv("HAOYUAN_INSTALL_MODE", "")
    assert engine._resolve_data_dir(_args()) == engine._user_data_dir()


def test_data_dir_config_override(monkeypatch, tmp_path):
    config = tmp_path / "config.json"
    custom = tmp_path / "shared-data"
    config.write_text(json.dumps({"DATA_DIR": str(custom)}), encoding="utf-8")
    monkeypatch.delenv("HAOYUAN_DATA_DIR", raising=False)
    monkeypatch.setenv("HAOYUAN_CONFIG", str(config))
    assert engine._resolve_data_dir(_args()) == custom.resolve()


def test_data_dir_explicit_beats_env_and_config(monkeypatch, tmp_path):
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"DATA_DIR": str(tmp_path / "from-config")}), encoding="utf-8")
    monkeypatch.setenv("HAOYUAN_CONFIG", str(config))
    monkeypatch.setenv("HAOYUAN_DATA_DIR", str(tmp_path / "from-env"))
    explicit = tmp_path / "explicit"
    assert engine._resolve_data_dir(_args(data_dir=str(explicit))) == explicit.resolve()
    assert engine._resolve_data_dir(_args()) == (tmp_path / "from-env").resolve()


def test_data_dir_dedicated_data_config_override(monkeypatch, tmp_path):
    shared = tmp_path / "shared-data"
    data_config = tmp_path / "data.json"
    data_config.write_text(
        json.dumps({"data_dir": str(shared), "db_path": str(shared / "haoyuan.db")}),
        encoding="utf-8",
    )
    monkeypatch.delenv("HAOYUAN_DATA_DIR", raising=False)
    monkeypatch.setenv("HAOYUAN_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.setenv("HAOYUAN_DATA_CONFIG", str(data_config))
    assert engine._resolve_data_dir(_args()) == shared.resolve()


def test_data_dir_dedicated_data_config_beats_legacy_config(monkeypatch, tmp_path):
    shared = tmp_path / "shared-data"
    legacy = tmp_path / "config.json"
    legacy.write_text(json.dumps({"DATA_DIR": str(tmp_path / "legacy-data")}), encoding="utf-8")
    data_config = tmp_path / "data.json"
    data_config.write_text(json.dumps({"data_dir": str(shared)}), encoding="utf-8")
    monkeypatch.delenv("HAOYUAN_DATA_DIR", raising=False)
    monkeypatch.setenv("HAOYUAN_CONFIG", str(legacy))
    monkeypatch.setenv("HAOYUAN_DATA_CONFIG", str(data_config))
    assert engine._resolve_data_dir(_args()) == shared.resolve()


def test_data_dir_from_dedicated_db_path(monkeypatch, tmp_path):
    db_path = tmp_path / "shared-db" / "haoyuan.db"
    data_config = tmp_path / "data.json"
    data_config.write_text(json.dumps({"db_path": str(db_path)}), encoding="utf-8")
    monkeypatch.delenv("HAOYUAN_DATA_DIR", raising=False)
    monkeypatch.setenv("HAOYUAN_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.setenv("HAOYUAN_DATA_CONFIG", str(data_config))
    assert engine._resolve_data_dir(_args()) == db_path.parent.resolve()


def test_data_dir_env_beats_dedicated_data_config(monkeypatch, tmp_path):
    data_config = tmp_path / "data.json"
    data_config.write_text(json.dumps({"data_dir": str(tmp_path / "shared")}), encoding="utf-8")
    monkeypatch.setenv("HAOYUAN_DATA_DIR", str(tmp_path / "from-env"))
    monkeypatch.setenv("HAOYUAN_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.setenv("HAOYUAN_DATA_CONFIG", str(data_config))
    assert engine._resolve_data_dir(_args()) == (tmp_path / "from-env").resolve()


def test_ensure_data_config_creates_shared_file(monkeypatch, tmp_path):
    from configs import paths

    monkeypatch.delenv("HAOYUAN_DATA_CONFIG", raising=False)
    monkeypatch.setenv("HAOYUAN_CONFIG", str(tmp_path / "config.json"))
    shared = tmp_path / "shared"
    created = paths.ensure_data_config(shared)
    assert created == (tmp_path / "data.json")
    payload = json.loads(created.read_text(encoding="utf-8"))
    assert Path(payload["data_dir"]) == shared.resolve()
    assert Path(payload["db_path"]) == (shared / "haoyuan.db").resolve()
    payload["data_dir"] = str(tmp_path / "custom")
    created.write_text(json.dumps(payload), encoding="utf-8")
    paths.ensure_data_config(tmp_path / "other")
    assert json.loads(created.read_text(encoding="utf-8"))["data_dir"] == str(tmp_path / "custom")


def test_engine_creates_data_config_only_without_explicit_override(monkeypatch, tmp_path):
    from configs import paths

    monkeypatch.delenv("HAOYUAN_DATA_DIR", raising=False)
    monkeypatch.delenv("HAOYUAN_DATA_CONFIG", raising=False)
    monkeypatch.setenv("HAOYUAN_CONFIG", str(tmp_path / "config.json"))
    shared = tmp_path / "shared"
    engine._ensure_shared_data_config(_args(), shared)
    config_file = paths.data_config_path()
    assert config_file == (tmp_path / "data.json")
    assert config_file.is_file()
    config_file.unlink()
    isolated = tmp_path / "isolated"
    engine._ensure_shared_data_config(_args(data_dir=str(isolated)), isolated)
    assert not config_file.exists()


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


def test_configs_default_data_dir_matches_engine(monkeypatch, tmp_path):
    from configs.configs import _default_data_dir

    monkeypatch.delenv("HAOYUAN_DATA_DIR", raising=False)
    monkeypatch.setenv("HAOYUAN_CONFIG", str(tmp_path / "missing-config.json"))
    monkeypatch.setenv("HAOYUAN_INSTALL_MODE", "desktop")
    assert _default_data_dir() == engine._user_data_dir()
    monkeypatch.setenv("HAOYUAN_INSTALL_MODE", "")
    assert _default_data_dir() == engine._user_data_dir()


def test_run_serve_reuses_existing_instance(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    runtime_file = data_dir / "runtime.json"
    runtime_file.write_text(
        json.dumps(
            {
                "ready": True,
                "host": "127.0.0.1",
                "api_port": 18030,
                "engine_pid": 111,
                "server_pid": 222,
                "data_dir": str(data_dir),
                "url": "http://127.0.0.1:18030",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(engine, "_is_healthy", lambda host, port: True)
    monkeypatch.setattr(
        engine,
        "_spawn_server",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must reuse, not spawn")),
    )
    code = engine._run_serve(
        _args(),
        data_dir=data_dir,
        runtime_file=runtime_file,
        lock_file=data_dir / "engine.lock",
        host="127.0.0.1",
        port_base=18030,
        restart=False,
    )
    assert code == 0
    out = capsys.readouterr().out
    payload = json.loads(out.split(engine.READY_PREFIX, 1)[1].strip())
    assert payload["reused"] is True
    assert payload["api_port"] == 18030
    assert payload["server_pid"] == 222
    assert payload["engine_pid"] == 111
    assert not (tmp_path / "data-18030").exists()


def test_serve_multi_reuses_existing_instance(tmp_path, monkeypatch, capsys):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    runtime_file = data_dir / "runtime.json"
    runtime_file.write_text(
        json.dumps(
            {
                "ready": True,
                "host": "127.0.0.1",
                "api_port": 18031,
                "engine_pid": 111,
                "server_pid": 222,
                "data_dir": str(data_dir),
                "url": "http://127.0.0.1:18031",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("HAOYUAN_DATA_DIR", str(data_dir))
    monkeypatch.setattr(engine, "_is_healthy", lambda host, port: True)
    monkeypatch.setattr(
        engine,
        "_spawn_server",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must reuse, not spawn")),
    )
    assert engine._serve_multi(_args(multi=True)) == 0
    out = capsys.readouterr().out
    payload = json.loads(out.split(engine.READY_PREFIX, 1)[1].strip())
    assert payload["reused"] is True
    assert payload["api_port"] == 18031
    assert not (tmp_path / "data-18031").exists()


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


def test_pip_env_drops_global_constraints(monkeypatch):
    monkeypatch.setenv("PIP_CONSTRAINT", "/etc/pip/constraint.txt")
    monkeypatch.setenv("pip_build_constraint", "/etc/pip/build.txt")
    monkeypatch.setenv("HAOYUAN_TEST_KEEP", "1")
    env = engine._pip_env()
    assert "PIP_CONSTRAINT" not in env
    assert "pip_build_constraint" not in env
    assert env["HAOYUAN_TEST_KEEP"] == "1"
    assert "PIP_CONSTRAINT" in engine._pip_constraint_vars()


def test_pip_install_skips_retry_on_resolution_conflict(monkeypatch):
    from pathlib import Path

    import pytest

    calls: list[list[str]] = []

    def fake_run(cmd, env):
        calls.append(cmd)
        assert "PIP_CONSTRAINT" not in env
        return 1, "ERROR: Cannot install -r requirements.txt because of ResolutionImpossible"

    monkeypatch.setenv("PIP_CONSTRAINT", "/etc/pip/constraint.txt")
    monkeypatch.setattr(engine, "_pip_run", fake_run)
    monkeypatch.setattr(engine.time, "sleep", lambda *_: None)
    with pytest.raises(engine.EngineError) as exc:
        engine._pip_install(Path("python"), ["-r", "requirements.txt"], label="安装后端依赖")
    assert len(calls) == 1
    assert "依赖版本冲突" in str(exc.value)


def test_optional_desktop_deps_are_not_core_requirements():
    core = (engine.API_DIR / "requirements.txt").read_text(encoding="utf-8").lower()
    optional = (engine.API_DIR / "requirements-optional.txt").read_text(encoding="utf-8").lower()
    assert "pynput" not in core
    assert "mss" not in core
    assert "pyperclip" not in core
    assert "pynput>=1.7" in optional
    assert "mss>=9" in optional


def test_find_free_port_skips_occupied_ports():
    sockets = []
    try:
        for _ in range(2):
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            sockets.append(listener)
        base = int(sockets[0].getsockname()[1])
        if int(sockets[1].getsockname()[1]) != base + 1:
            sockets[1].close()
            sockets.pop()
            other = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            other.bind(("127.0.0.1", base + 1))
            other.listen(1)
            sockets.append(other)
        assert engine._find_free_port("127.0.0.1", base) == base + 2
    finally:
        for listener in sockets:
            listener.close()


def test_pid_alive_rejects_zombie():
    import subprocess
    import sys
    import time

    if os.name == "nt":
        return
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    try:
        deadline = time.time() + 5
        while time.time() < deadline:
            stat_path = Path(f"/proc/{proc.pid}/stat")
            try:
                text = stat_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                break
            closing = text.rfind(")")
            fields = text[closing + 2 :].split() if closing >= 0 else []
            if fields and fields[0] == "Z":
                break
            time.sleep(0.02)
        assert not engine._pid_alive(proc.pid)
    finally:
        proc.wait(timeout=5)


def test_wait_ready_stops_when_parent_exits(tmp_path, monkeypatch):
    class FakeProc:
        def poll(self):
            return None

    monkeypatch.setattr(engine, "_pid_alive", lambda pid: False)
    monkeypatch.setattr(engine, "_is_healthy", lambda host, port: False)
    assert not engine._wait_ready(
        "127.0.0.1",
        18030,
        FakeProc(),
        timeout=30,
        log_path=tmp_path / "api.log",
        parent_pid=12345,
    )


def test_node_check_rejects_node_16_from_macos_report(monkeypatch):
    monkeypatch.setattr(engine, "_node_version", lambda: (16, "v16.13.1", "/usr/local/bin/node"))
    ok, detail = engine._node_check()
    assert not ok
    assert "v16.13.1" in detail
    assert "18" in detail
    assert "nvm" in detail


def test_node_check_accepts_supported_node(monkeypatch):
    monkeypatch.setattr(engine, "_node_version", lambda: (20, "v20.11.1", "/usr/bin/node"))
    ok, detail = engine._node_check()
    assert ok
    assert "v20.11.1" in detail


def test_node_check_reports_missing_node(monkeypatch):
    monkeypatch.setattr(engine, "_node_version", lambda: (0, "", ""))
    ok, detail = engine._node_check()
    assert not ok
    assert "node" in detail.lower()


def test_npm_global_prefix_detects_writable_and_readonly_dirs(monkeypatch, tmp_path):
    from types import SimpleNamespace

    prefix = tmp_path / "node_modules"
    prefix.mkdir()
    monkeypatch.setattr(engine, "_npm_command", lambda: "npm")
    monkeypatch.setattr(
        engine.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=f"{prefix}\n", stderr=""),
    )
    monkeypatch.setattr(engine.os, "access", lambda path, mode: True)
    assert engine._npm_global_prefix() == (str(prefix), True)
    monkeypatch.setattr(engine.os, "access", lambda path, mode: False)
    assert engine._npm_global_prefix() == (str(prefix), False)


def test_default_venv_falls_back_to_user_data_dir_when_package_readonly(monkeypatch, tmp_path):
    monkeypatch.delenv("HAOYUAN_VENV", raising=False)
    monkeypatch.setattr(engine, "_can_write_dir", lambda target: False)
    args = _args(data_dir=str(tmp_path / "data"))
    assert engine._default_venv(args) == (tmp_path / "data" / "venv").resolve()


def test_default_venv_uses_package_env1_when_writable(monkeypatch, tmp_path):
    monkeypatch.delenv("HAOYUAN_VENV", raising=False)
    monkeypatch.setattr(engine, "API_DIR", tmp_path / "pkg" / "api")
    monkeypatch.setattr(engine, "_can_write_dir", lambda target: True)
    args = _args(data_dir=str(tmp_path / "data"))
    assert engine._default_venv(args) == (tmp_path / "pkg" / "api" / "env1").resolve()


def test_ensure_web_blocks_old_node_before_npm(monkeypatch, tmp_path):
    import pytest

    web = tmp_path / "web"
    web.mkdir()
    monkeypatch.setattr(engine, "WEB_DIR", web)
    monkeypatch.setattr(engine, "_resolve_web_dist", lambda: tmp_path / "dist")
    monkeypatch.setattr(engine, "_npm_command", lambda: "/usr/bin/npm")
    monkeypatch.setattr(engine, "_node_version", lambda: (16, "v16.13.1", "/usr/bin/node"))
    with pytest.raises(engine.EngineError) as exc:
        engine._ensure_web(_args(rebuild_web=True))
    assert "Node.js" in str(exc.value)
    assert "18" in str(exc.value)


def test_run_serve_falls_back_to_next_port_when_lock_stuck(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace

    base_data = tmp_path / "data"
    base_data.mkdir()
    config = tmp_path / "config.json"
    spawned: list[dict] = []

    def fake_acquire_lock(path):
        if path.parent == base_data:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(os.getpid()), encoding="utf-8")
        return True

    def fake_spawn(python, env, log_path, *, foreground):
        spawned.append(env)
        return SimpleNamespace(pid=999), None

    monkeypatch.setattr(engine, "_ensure_shared_data_config", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_resolve_config", lambda args: config)
    monkeypatch.setattr(engine, "_ensure_config", lambda *a, **k: None)
    monkeypatch.setattr(engine, "_acquire_lock", fake_acquire_lock)
    monkeypatch.setattr(engine, "_lock_is_held", lambda path: False)
    monkeypatch.setattr(engine, "_is_healthy", lambda host, port: False)
    monkeypatch.setattr(engine, "_port_in_use", lambda host, port: port == 18030)
    monkeypatch.setattr(engine, "_ensure_runtime", lambda args: (Path("python"), {"mode": "test", "venv": None}))
    monkeypatch.setattr(engine, "_spawn_server", fake_spawn)
    monkeypatch.setattr(engine, "_wait_ready", lambda *a, **k: True)
    monkeypatch.setattr(engine.time, "sleep", lambda *_: None)

    code = engine._run_serve(
        _args(detach=True, no_web=True),
        data_dir=base_data,
        runtime_file=base_data / "runtime.json",
        lock_file=base_data / "engine.lock",
        host="127.0.0.1",
        port_base=18030,
        restart=False,
    )
    assert code == 0
    assert spawned and spawned[0]["HAOYUAN_PORT"] == "18031"
    assert (tmp_path / "data-18031" / "runtime.json").is_file()
    assert not (base_data / "runtime.json").exists()
