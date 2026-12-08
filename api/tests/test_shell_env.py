from __future__ import annotations

import os

from core.contracts import ToolContext
from core.harness import harness_instance
from tools import dev


def _ctx(workspace) -> ToolContext:
    session = {"id": "test_shell_env", "workspace": str(workspace)}
    return ToolContext(runtime=harness_instance().runtime, session=session, workspace=str(workspace))


def test_child_env_strips_engine_runtime_wiring(monkeypatch):
    monkeypatch.setenv("HAOYUAN_DATA_DIR", "/live/data")
    monkeypatch.setenv("HAOYUAN_RUNTIME_FILE", "/live/data/runtime.json")
    monkeypatch.setenv("HAOYUAN_PORT", "8030")
    monkeypatch.setenv("HAOYUAN_CONFIG", "/live/config.json")
    monkeypatch.setenv("HAOYUAN_PLUGIN_CENTER_URL", "https://example.test")

    env = dev._child_env()

    for key in (
        "HAOYUAN_DATA_DIR",
        "HAOYUAN_RUNTIME_FILE",
        "HAOYUAN_PORT",
        "HAOYUAN_CONFIG",
    ):
        assert key not in env
    assert env["HAOYUAN_PLUGIN_CENTER_URL"] == "https://example.test"
    assert env["PYTHONUTF8"] == "1"


def test_run_shell_child_does_not_inherit_runtime_wiring(monkeypatch, tmp_path):
    monkeypatch.setenv("HAOYUAN_DATA_DIR", "/live/data")
    monkeypatch.setenv("HAOYUAN_RUNTIME_FILE", "/live/data/runtime.json")

    command = "set HAOYUAN" if os.name == "nt" else "env | grep '^HAOYUAN' || true"
    result = dev.run_shell(_ctx(tmp_path), {"command": command})

    assert "HAOYUAN_RUNTIME_FILE" not in result.upper()
    assert "HAOYUAN_DATA_DIR" not in result.upper()
