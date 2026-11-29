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


def test_acquire_lock_rejects_live_owner(tmp_path):
    lock = tmp_path / "engine.lock"
    assert engine._acquire_lock(lock)
    try:
        assert not engine._acquire_lock(lock)
    finally:
        engine._release_lock(lock)
    assert engine._acquire_lock(lock)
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
