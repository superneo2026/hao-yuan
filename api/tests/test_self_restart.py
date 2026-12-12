from __future__ import annotations

from core import self_restart
from core.contracts import ToolContext
from core.harness import harness_instance
from tools import dev


def _ctx(workspace) -> ToolContext:
    session = {"id": "test_self_restart", "workspace": str(workspace)}
    return ToolContext(runtime=harness_instance().runtime, session=session, workspace=str(workspace))


def test_detects_self_restart_commands(monkeypatch):
    monkeypatch.setenv("HAOYUAN_SERVICE_NAME", "haoyuan.service")
    for command in (
        "systemctl restart haoyuan",
        "systemctl --no-block stop haoyuan.service",
        "service haoyuan restart",
        "pkill -f haoyuan",
        "python api/haoyuan_engine.py stop",
        "python api/haoyuan_engine.py serve --restart --detach",
        "bash deploy/restart.sh",
    ):
        assert self_restart.is_self_restart_command(command), command


def test_ignores_unrelated_services(monkeypatch):
    monkeypatch.setenv("HAOYUAN_SERVICE_NAME", "haoyuan.service")
    for command in (
        "systemctl restart nginx",
        "systemctl restart haoyuan-extension",
        "service nginx restart",
        "git push origin master",
    ):
        assert not self_restart.is_self_restart_command(command), command


def test_run_shell_queues_instead_of_killing_the_run(monkeypatch, tmp_path):
    request_file = tmp_path / "restart.request.json"
    monkeypatch.setenv("HAOYUAN_RESTART_REQUEST_FILE", str(request_file))
    monkeypatch.setenv("HAOYUAN_SERVICE_NAME", "haoyuan.service")

    result = dev.run_shell(_ctx(tmp_path), {"command": "systemctl restart haoyuan"})

    assert "self-restart guard" in result
    assert "queued" in result
    request = self_restart.read_request()
    assert request is not None
    assert request["session_id"] == "test_self_restart"
    assert request["service"] == "haoyuan.service"

    self_restart.clear_request()
    assert self_restart.read_request() is None


def test_guard_can_be_disabled(monkeypatch, tmp_path):
    request_file = tmp_path / "restart.request.json"
    monkeypatch.setenv("HAOYUAN_RESTART_REQUEST_FILE", str(request_file))
    monkeypatch.setenv("HAOYUAN_SELF_RESTART_GUARD", "0")

    assert dev._defer_self_restart(_ctx(tmp_path), "systemctl restart haoyuan") is None
    assert not request_file.exists()
