from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from configs.configs import GITIGNORE_PLUGINS_DIR, PLUGINS_DIR

PLUGIN_DIR = next(
    (
        directory / "remote-desktop"
        for directory in (PLUGINS_DIR, GITIGNORE_PLUGINS_DIR)
        if (directory / "remote-desktop").is_dir()
    ),
    PLUGINS_DIR / "remote-desktop",
)


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, PLUGIN_DIR / filename)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_guacamole_instruction_roundtrip():
    plugin = _load("test_remote_desktop_plugin", "plugin.py")
    original = ["select", "vnc"]
    encoded = plugin._encode_instruction(original)
    assert encoded == "6.select,3.vnc;"
    assert plugin._parse_instruction(encoded.rstrip(";")) == original


def test_guacamole_parse_multiple_elements():
    plugin = _load("test_remote_desktop_plugin_parse", "plugin.py")
    assert plugin._parse_instruction("4.args,13.VERSION_1_3_0,8.hostname") == [
        "args",
        "VERSION_1_3_0",
        "hostname",
    ]


def test_guac_params_defaults_and_overrides():
    plugin = _load("test_remote_desktop_plugin_params", "plugin.py")
    rdp = plugin._guac_params({"kind": "rdp", "target": {"hostname": "10.0.0.5", "username": "u", "password": "p"}})
    assert rdp["protocol"] == "rdp"
    assert rdp["hostname"] == "10.0.0.5"
    assert rdp["port"] == "3389"
    assert rdp["ignore-cert"] == "true"
    vnc = plugin._guac_params({"kind": "vnc", "target": {"hostname": "h", "port": 5901}})
    assert vnc["port"] == "5901"


def test_public_host_hides_secrets():
    plugin = _load("test_remote_desktop_plugin_public", "plugin.py")
    host = {
        "id": "abc",
        "name": "box",
        "kind": "rdp",
        "target": {"hostname": "h", "password": "secret", "private-key": "k", "port": 3389},
    }
    public = plugin._public_host(host)
    assert public["target"] == {"hostname": "h", "port": 3389}


def test_controller_url_normalization():
    plugin = _load("test_remote_desktop_plugin_node", "plugin.py")
    assert plugin._normalize_controllers("http://a:1/\nhttp://b:2\nhttp://a:1") == ["http://a:1", "http://b:2"]
    assert plugin._normalize_controllers(["http://a:1/"]) == ["http://a:1"]
    assert plugin._normalize_controllers("") == []


def test_remote_url_normalization():
    plugin = _load("test_remote_desktop_plugin_remote", "plugin.py")
    assert plugin._normalize_remote_url("haoyuan.example.com/") == "https://haoyuan.example.com"
    assert plugin._normalize_remote_url("ws://1.2.3.4:8030/") == "http://1.2.3.4:8030"
    assert plugin._normalize_remote_url("wss://h/") == "https://h"
    assert plugin._normalize_remote_url("") == ""


def test_relay_ticket_roundtrip():
    plugin = _load("test_remote_desktop_plugin_relay", "plugin.py")
    ticket = plugin._issue_relay_ticket({"url": "https://x"}, {"ticket": "abc", "ws": "/remote-desktop/ws"})
    assert ticket in plugin._relay_tickets
    entry = plugin._relay_tickets.pop(ticket)
    assert entry["remote_ticket"] == "abc"
    assert entry["remote_ws"] == "/remote-desktop/ws"


def test_agent_safe_join(tmp_path):
    agent = _load("test_remote_desktop_agent", "agent.py")
    root = tmp_path / "root"
    root.mkdir()
    inside = agent._safe_join(str(root), "HaoYuanDownloads/a.txt")
    assert Path(inside).as_posix().endswith("HaoYuanDownloads/a.txt")
    assert inside.startswith(str(root.resolve()))
    absolute = agent._safe_join(str(root), "/etc/passwd")
    assert absolute == str((root / "etc" / "passwd").resolve())
    for bad in ("../etc/passwd", "../../etc/passwd", "a/../../etc/passwd"):
        try:
            agent._safe_join(str(root), bad)
        except ValueError:
            continue
        raise AssertionError(f"expected path traversal to be rejected: {bad}")
