from __future__ import annotations

import json
import os

from core import outcome


def test_normalize_shell_treats_python_m_pip_and_pip_as_equal():
    assert outcome.normalize_shell("python -m pip install edge-tts") == outcome.normalize_shell(
        "pip   install   edge-tts"
    )


def test_install_loop_detects_repeated_system_pip_installs():
    commands = [
        "pip install edge-tts --quiet",
        "python -m pip install --quiet edge-tts python-multipart",
        "pip install edge-tts",
    ]
    assert outcome.install_loop(commands) is True


def test_install_loop_ignores_venv_installs():
    commands = [
        ".venv/Scripts/python.exe -m pip install edge-tts",
        r".venv\Scripts\python.exe -m pip install edge-tts",
    ]
    assert outcome.install_loop(commands) is False


def test_install_loop_ignores_non_install_activity():
    commands = ["echo budget", "ls -la", "cat ref.html"]
    assert outcome.install_loop(commands) is False


def test_strategy_switch_hint_mentions_venv_mirror_and_light_path():
    hint = outcome.strategy_switch_hint(["pip install edge-tts"], r"D:\ws")
    assert "venv" in hint
    assert "pypi.tuna.tsinghua.edu.cn" in hint
    assert "minimal" in hint or "最小" in hint


def test_collect_served_urls_from_commands():
    commands = [
        "python -m http.server 8080 --bind 0.0.0.0",
        "uvicorn main:app --host 0.0.0.0 --port 8070",
        "python -m pip install x",
    ]
    urls = outcome.collect_served_urls(commands)
    assert "http://127.0.0.1:8080/" in urls
    assert "http://127.0.0.1:8070/" in urls
    # pip install has no port; it must not leak a bogus URL.
    assert all("://" in url for url in urls)


def test_collect_served_urls_from_runtime_json(tmp_path):
    backend = tmp_path / "backend"
    backend.mkdir()
    (backend / "runtime.json").write_text(
        json.dumps({"service": "haoyuan-discussion", "api_port": 8071, "url": "http://127.0.0.1:8071/"}),
        encoding="utf-8",
    )
    urls = outcome.collect_served_urls([], str(tmp_path))
    assert "http://127.0.0.1:8071/" in urls


def test_out_of_workspace_writes(tmp_path):
    inside = str(tmp_path / "ok.txt")
    outside = "C:\\Windows\\Temp\\escape.txt" if tmp_path.drive.upper().startswith("C") else "/tmp/escape.txt"
    flagged = outcome.out_of_workspace_writes([inside, outside], str(tmp_path))
    assert inside not in flagged
    assert os.path.realpath(outside) in flagged


def test_build_manifest_contains_access_missing_and_next_steps(tmp_path):
    manifest = outcome.build_manifest(
        session_id="s1",
        run_id="r1",
        status="partial",
        reason="budget",
        steps=42,
        workspace=str(tmp_path),
        produced=[str(tmp_path / "index.html")],
        missing=[],
        served_urls=["http://127.0.0.1:8088/"],
        out_of_workspace=[],
        shell_calls=["python -m http.server 8088"],
    )
    assert manifest["schema"] == outcome.MANIFEST_SCHEMA
    assert manifest["access"]["served_urls"] == ["http://127.0.0.1:8088/"]
    assert any("http://127.0.0.1:8088/" in step for step in manifest["next_steps"])
    assert manifest["steps"] == 42


def test_write_manifest_round_trips(tmp_path):
    manifest = outcome.build_manifest(
        session_id="s2",
        run_id="r2",
        status="error",
        reason="no progress",
        steps=5,
        workspace=str(tmp_path),
        produced=[],
        missing=["plan.html"],
        served_urls=[],
        out_of_workspace=[],
        shell_calls=["pip install edge-tts", "pip install edge-tts"],
    )
    path = outcome.write_manifest(str(tmp_path), "s2", manifest)
    assert path and path.endswith(".json")
    loaded = json.loads(open(path, encoding="utf-8").read())
    assert loaded["session_id"] == "s2"
    assert loaded["install_loop"] is True
